"""Builds one YOLO training set from RDD2022 India, BharatPotHole and DataCluster.

    python -m backend.scripts.build_finetune_dataset            # -> data/finetune

Class order matches the pretrained head (D00, D10, D20, D40) so fine-tuning
keeps what the weights already know.

Splits are made by GROUP, never by image, because neighbouring frames of one
road or video are near-duplicates and would leak between train and test:
  RDD2022 India  groups of 40 consecutive image numbers
  BharatPotHole  the source video (filename prefix before "_frame")
  DataCluster    the uploader id embedded in the filename
Each group goes ~80% train / 10% val / 10% test by a stable hash. Train+val
feed the trainer; `heldout/<source>/test` is only for scoring afterwards, in
the layout eval_perception.py reads (--format yolo).

BharatPotHole labels potholes only, so its cracks are unlabelled; to avoid
teaching the model that those cracks are background, only 1 in 10 of its
empty frames is kept for training. DataCluster images are 12 MP phone photos;
they are downscaled to 1280 px (labels are normalised, so unaffected).
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import pathlib
import shutil
import xml.etree.ElementTree as ET

from PIL import Image

CLASSES = ["D00", "D10", "D20", "D40"]
RDD = pathlib.Path("data/rdd2022/India/train")
BHARAT = pathlib.Path("data/external/bharatpothole/BharatPotHole/BharatPotHole")
CLUSTER = pathlib.Path("data/external/datacluster/dataset")
NEG_KEEP = 10  # keep 1 in N empty BharatPotHole frames for training


def split_of(group: str) -> str:
    h = int(hashlib.md5(group.encode()).hexdigest(), 16) % 10
    return "val" if h == 8 else "test" if h == 9 else "train"


def link(src: pathlib.Path, dst: pathlib.Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return
    try:
        os.link(src, dst)  # no extra disk
    except OSError:
        shutil.copy2(src, dst)


def yolo_row(cls: int, x1: float, y1: float, x2: float, y2: float, w: float, h: float) -> str | None:
    x1, x2 = sorted((min(max(x1, 0), w), min(max(x2, 0), w)))
    y1, y2 = sorted((min(max(y1, 0), h), min(max(y2, 0), h)))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    return f"{cls} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}"


def voc_rows(xml_path: pathlib.Path, names: dict[str, int]) -> list[str]:
    root = ET.parse(xml_path).getroot()
    size = root.find("size")
    w, h = float(size.findtext("width")), float(size.findtext("height"))
    rows = []
    for o in root.iter("object"):
        cls = names.get((o.findtext("name") or "").strip())
        box = o.find("bndbox")
        if cls is None or box is None:
            continue
        r = yolo_row(cls, *(float(box.findtext(k)) for k in ("xmin", "ymin", "xmax", "ymax")), w, h)
        if r:
            rows.append(r)
    return rows


def bharat_rows(txt: pathlib.Path) -> list[str]:
    rows = []
    for line in txt.read_text().splitlines():
        p = line.split()
        if len(p) < 5:
            continue
        v = [float(x) for x in p[1:]]
        if len(v) == 4:
            cx, cy, w, h = v
            x1, y1, x2, y2 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
        else:  # polygon rows -> bounding box
            xs, ys = v[0::2], v[1::2]
            x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
        # Already normalised; scale up so yolo_row's pixel-size filter applies sensibly.
        r = yolo_row(3, x1 * 1000, y1 * 1000, x2 * 1000, y2 * 1000, 1000.0, 1000.0)
        if r:
            rows.append(r)
    return rows


class Writer:
    def __init__(self, out: pathlib.Path):
        self.out = out
        self.counts: dict = collections.defaultdict(lambda: collections.Counter())

    def add(self, source: str, split: str, name: str, image_src: pathlib.Path | Image.Image, rows: list[str]) -> None:
        if split == "test":
            base = self.out / "heldout" / source / "test"
        else:
            base = self.out
        img_dir = base / "images" / split if split != "test" else base / "images"
        lab_dir = base / "labels" / split if split != "test" else base / "labels"
        img_dir.mkdir(parents=True, exist_ok=True)
        lab_dir.mkdir(parents=True, exist_ok=True)
        dst = img_dir / f"{source}_{name}.jpg"
        if isinstance(image_src, Image.Image):
            image_src.save(dst, quality=90)
        else:
            link(image_src, dst)
        (lab_dir / f"{source}_{name}.txt").write_text("\n".join(rows) + ("\n" if rows else ""))
        c = self.counts[f"{source}/{split}"]
        c["images"] += 1
        c["boxes"] += len(rows)


def build_rdd(w: Writer) -> None:
    names = {c: i for i, c in enumerate(CLASSES)}
    for img in sorted((RDD / "images").glob("*.jpg")):
        xml = RDD / "annotations" / "xmls" / f"{img.stem}.xml"
        if not xml.exists():
            continue
        group = f"rdd-block-{int(img.stem.split('_')[-1]) // 40}"
        w.add("rdd", split_of(group), img.stem, img, voc_rows(xml, names))


def build_bharat(w: Writer) -> None:
    for sub in ("train", "valid", "test"):
        for img in sorted((BHARAT / sub / "images").glob("*.jpg")):
            rows = bharat_rows(BHARAT / sub / "labels" / f"{img.stem}.txt")
            split = split_of(img.name.split("_frame")[0])
            if split != "test" and not rows:  # sparse negatives for training only
                if int(hashlib.md5(img.name.encode()).hexdigest(), 16) % NEG_KEEP:
                    continue
            w.add("bharat", split, img.stem.replace(".", "_"), img, rows)


def build_cluster(w: Writer) -> None:
    seen: set[str] = set()
    for img in sorted(CLUSTER.rglob("*.jpg")):
        digest = hashlib.md5(img.read_bytes()).hexdigest()
        if digest in seen:
            continue  # the set ships many byte-identical copies
        seen.add(digest)
        xml = img.with_suffix(".xml")
        if not xml.exists():
            continue
        rows = voc_rows(xml, {"potholes": 3})
        parts = img.stem.split("_")  # <date>_<h>_<m>_<s>_<ms>_000_<uploader>_F_<w>_<h>
        uploader = parts[6] if len(parts) > 6 else img.stem
        with Image.open(img) as im:
            im = im.convert("RGB")
            im.thumbnail((1280, 1280))
            w.add("cluster", split_of(f"cluster-{uploader}"), digest[:12], im, rows)


def sanity_check(out: pathlib.Path) -> None:
    """Fails loudly if a train/val image also sits in a heldout set, or lacks a label file."""
    heldout = {p.name for d in out.glob("heldout/*/test/images") for p in d.glob("*.*")}
    for split in ("train", "val"):
        names = {p.name for p in (out / "images" / split).glob("*.*")}
        if names & heldout:
            raise RuntimeError(f"{len(names & heldout)} {split} images also in a heldout test set")
        missing = [n for n in names if not (out / "labels" / split / f"{pathlib.Path(n).stem}.txt").exists()]
        if missing:
            raise RuntimeError(f"{len(missing)} {split} images have no label file")
    print("sanity check passed: no train/heldout overlap, every image has a label file")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("data/finetune"))
    args = ap.parse_args()
    if args.out.exists():
        shutil.rmtree(args.out)
    w = Writer(args.out.resolve())
    for fn in (build_rdd, build_bharat, build_cluster):
        fn(w)
    (w.out / "data.yaml").write_text(
        f"path: {w.out}\ntrain: images/train\nval: images/val\nnames:\n"
        + "".join(f"  {i}: {c}\n" for i, c in enumerate(CLASSES))
    )
    sanity_check(w.out)
    summary = {k: dict(v) for k, v in sorted(w.counts.items())}
    (w.out / "summary.json").write_text(json.dumps(summary, indent=2))
    for k, v in summary.items():
        print(f"{k:16s} {v['images']:6d} images {v['boxes']:6d} boxes")


if __name__ == "__main__":
    main()
