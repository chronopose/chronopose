"""YOLO26l-pose overlay. Postures are geometric estimates in image coordinates."""
import time
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from action_head import ActionHead
from PIL import Image, ImageDraw, ImageFont

EDGES = ((0,1),(0,2),(1,3),(2,4),(5,6),(5,7),(7,9),(6,8),(8,10),
         (5,11),(6,12),(11,12),(11,13),(13,15),(12,14),(14,16))


def overlap(a, b):
    wh = np.maximum(0, np.minimum(a[2:], b[2:]) - np.maximum(a[:2], b[:2]))
    intersection = np.prod(wh)
    return intersection / max(1, np.prod(a[2:]-a[:2]) + np.prod(b[2:]-b[:2]) - intersection)


class Detector:
    def __init__(self):
        opts = ort.SessionOptions()
        opts.enable_mem_pattern = False
        opts.intra_op_num_threads = 4
        model = str(Path(__file__).with_name("yolo26l-pose.onnx"))
        providers = ["DmlExecutionProvider", "CPUExecutionProvider"]
        try:
            self.session = ort.InferenceSession(model, opts, providers=providers)
            self.session.run(None, {self.session.get_inputs()[0].name: np.zeros((1,3,640,640), np.float32)})
        except RuntimeError:
            self.session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
        self.backend = "GPU · DirectML" if self.session.get_providers()[0] == providers[0] else "CPU"
        self.input = self.session.get_inputs()[0].name
        self.tracks = {}
        self.serial = 0
        self.observations = {}
        self.actions = ActionHead()
        self.font = ImageFont.truetype("segoeui.ttf", 17)

    def annotate(self, frame):
        h, w = frame.shape[:2]
        gain = min(640/w, 640/h)
        nw, nh = max(1,round(w*gain)), max(1,round(h*gain))
        x, y = (640-nw)//2, (640-nh)//2
        canvas = np.full((640,640,3), 114, np.uint8)
        canvas[y:y+nh,x:x+nw] = cv2.resize(frame, (nw,nh))
        raw = self.session.run(None, {self.input:cv2.dnn.blobFromImage(canvas, 1/255, swapRB=True)})[0][0]
        rows = raw[(raw[:,4] >= .38) & (raw[:,5] == 0)]
        boxes = np.clip((rows[:,:4] - [x,y,x,y])/gain, 0, [w-1,h-1,w-1,h-1])
        now = time.monotonic()
        self.tracks = {i:t for i,t in self.tracks.items() if now-t["seen"] < 1}
        pairs = sorted(((overlap(t["box"],box),i,j) for i,t in self.tracks.items()
                        for j,box in enumerate(boxes)), reverse=True)
        used, assigned = set(), {}
        for score,i,j in pairs:
            if score >= .25 and i not in used and j not in assigned:
                used.add(i)
                assigned[j] = i
        labels = []
        self.observations = {}
        for j,(row, box) in enumerate(zip(rows, boxes)):
            if j not in assigned:
                self.serial += 1
                assigned[j] = self.serial
            i = assigned[j]
            pts = row[6:].reshape(17,3).copy()
            pts[:,:2] = (pts[:,:2]-[x,y])/gain
            inside = ((pts[:,0]>=0)&(pts[:,1]>=0)&(pts[:,0]<w)&(pts[:,1]<h))
            pts[~inside,2] = 0
            history = self.tracks.get(i, {}).get("history", [])
            display = self.actions.predict(history, now, pts, w, h)
            self.observations[i] = display
            self.tracks[i] = dict(box=box, seen=now, history=history)
            coords = pts[:,:2].round().astype(int)
            for a,b in EDGES:
                if min(pts[a,2],pts[b,2]) >= .5:
                    cv2.line(frame, tuple(coords[a]), tuple(coords[b]), (74,224,246), 2, cv2.LINE_AA)
            for p,k in zip(coords,pts[:,2]):
                if k >= .5:
                    cv2.circle(frame, tuple(p), 3, (236,110,239), -1, cv2.LINE_AA)
            left,t,r,b = box.astype(int)
            cv2.rectangle(frame,(left,t),(r,b),(157,201,87),1)
            labels.append((left,t,f"#{i}  {display}"))
        if labels:
            rgb = Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
            draw = ImageDraw.Draw(rgb)
            for left,t,label in labels:
                width = int(draw.textlength(label,font=self.font))+8
                left,t = max(0,min(left,w-width)), max(0,min(t-25,h-24))
                draw.rectangle((left,t,left+width,t+24),fill="#17252e")
                draw.text((left+4,t+1),label,font=self.font,fill="white")
            frame[:] = cv2.cvtColor(np.asarray(rgb),cv2.COLOR_RGB2BGR)
        return f"{self.backend}   ·   Людей в кадре: {len(labels)}"
