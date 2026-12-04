"""Measure face positions on CPU in a finished master. Runs in the studio face detector environment."""
import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from insightface.model_zoo.retinaface import RetinaFace


def shots(source, model):
    cv2.setNumThreads(1)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
    detector = RetinaFace(str(model), session=session)
    detector.prepare(ctx_id=-1, input_size=(640, 640), det_thresh=0.35)
    # Sample the actual composited master, including its camera movements and titles.
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-hwaccel", "none", "-threads", "2", "-i", str(source),
           "-an", "-filter_threads", "1", "-vf", "fps=2:start_time=0,scale=640:360",
           "-c:v", "rawvideo", "-threads", "1", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    previous = None
    ranges = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as decode:
        index = 0
        while raw := decode.stdout.read(640 * 360 * 3):
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(360, 640, 3)
            preview = cv2.resize(frame, (24, 16), interpolation=cv2.INTER_AREA)
            if previous is None or np.mean(cv2.absdiff(preview, previous)) > 24:
                ranges.append({"start": index / 2, "left": 1, "right": 0})
            previous = preview
            shot = ranges[-1]
            boxes, _ = detector.detect(frame)
            for left, _, right, _, _ in boxes:
                # Give a detected head room for hair, headdress and shoulders.
                margin = max(24, (right - left) * 0.85)
                shot["left"] = min(shot["left"], max(0, float(left - margin) / 640))
                shot["right"] = max(shot["right"], min(1, float(right + margin) / 640))
            index += 1
        if decode.wait() or not ranges:
            raise ValueError("Could not sample master for framing")
    return ranges


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("model", type=Path)
    args = parser.parse_args()
    print(json.dumps(shots(args.source, args.model)))
