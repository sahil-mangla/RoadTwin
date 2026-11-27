"""Fine-tunes the road-damage detector on data/finetune (see build_finetune_dataset).

    python -m backend.scripts.finetune_detector --epochs 30
    python -m backend.scripts.finetune_detector --epochs 1 --fraction 0.05 --name timing   # time a slice

Starts from the current weights, keeps the class order, and writes
data/runs/<name>/weights/best.pt. Compare against the old weights with
eval_perception.py on the heldout/ folders before swapping anything into
YOLO_WEIGHTS_PATH.
"""

from __future__ import annotations

import argparse
import pathlib

from ultralytics import YOLO


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--weights", default="models/oracl4_yolov8s.pt")
    ap.add_argument("--data", type=pathlib.Path, default=pathlib.Path("data/finetune/data.yaml"))
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--fraction", type=float, default=1.0)
    ap.add_argument("--device", default="mps", help="mps (Apple), 0 (first CUDA GPU) or cpu")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--lr0", type=float, default=0.002, help="lower than from-scratch, to keep what the weights know")
    ap.add_argument("--patience", type=int, default=8)
    ap.add_argument("--name", default="finetune")
    ap.add_argument("--project", type=pathlib.Path, default=pathlib.Path("data/runs"))
    ap.add_argument("--cache", choices=["ram", "disk"], help="cache images (faster epochs, more memory/disk)")
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    last = args.project / args.name / "weights" / "last.pt"
    if args.resume and not last.exists():
        raise SystemExit(f"cannot resume: {last} does not exist")
    if not args.resume and not pathlib.Path(args.weights).exists():
        raise SystemExit(f"weights not found: {args.weights}")
    if not args.data.exists():
        raise SystemExit(f"{args.data} not found; run backend.scripts.build_finetune_dataset first")

    model = YOLO(str(last) if args.resume else args.weights)
    model.train(
        data=str(args.data),
        epochs=args.epochs,
        batch=args.batch,
        imgsz=args.imgsz,
        fraction=args.fraction,
        device=args.device,
        workers=args.workers,
        lr0=args.lr0,
        cos_lr=True,
        patience=args.patience,
        project=str(args.project.resolve()),
        cache=args.cache or False,
        name=args.name,
        exist_ok=True,
        resume=args.resume,
        plots=False,
    )


if __name__ == "__main__":
    main()
