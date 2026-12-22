"""Crop pictures to the product. OWL-ViT (Google, Apache-2.0) finds where "a bottle" is in
a picture; the gallery then shows that part, with a little margin so the setting still
helps. Pictures where the product already fills most of the frame are left as they are.

Runs the int8 ONNX export (Xenova/owlvit-base-patch32, ~155 MB) on the CPU, loaded only
while cropping and freed afterwards. The crop is stored as a box (fractions of the width
and height), so the original picture is kept."""
import gc
import json

import numpy as np
from PIL import Image

REPO = "Xenova/owlvit-base-patch32"
SIDE = 768
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
MIN_SCORE = 0.10        # OWL-ViT scores are low in general; 0.1 is a confident find
FILL_KEEP = 0.60        # product already covers >60% of the picture -> keep the whole picture
MARGIN = 0.12           # keep 12% of the setting around the product
MIN_AREA = 0.04         # product smaller than 4% of the picture -> too small to zoom in on


class Cropper:
    def __init__(self):
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer
        model = hf_hub_download(REPO, "onnx/model_quantized.onnx")
        self.tok = Tokenizer.from_file(hf_hub_download(REPO, "tokenizer.json"))
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        so.intra_op_num_threads = 2
        self.sess = ort.InferenceSession(model, so, providers=["CPUExecutionProvider"])
        self.inputs = [i.name for i in self.sess.get_inputs()]

    def _text(self, phrases):
        ids, mask = [], []
        for p in phrases:
            e = self.tok.encode(p).ids[:16]
            ids.append(e + [0] * (16 - len(e)))
            mask.append([1] * len(e) + [0] * (16 - len(e)))
        return np.array(ids, dtype=np.int64), np.array(mask, dtype=np.int64)

    def boxes(self, path, phrases):
        """[(score, (x0, y0, x1, y1) as fractions)] for the best matches of any phrase."""
        im = Image.open(path).convert("RGB")
        px = np.asarray(im.resize((SIDE, SIDE), Image.BICUBIC), dtype=np.float32) / 255.0
        px = ((px - MEAN) / STD).transpose(2, 0, 1)[None]
        ids, mask = self._text(phrases)
        feed = {"pixel_values": px, "input_ids": ids, "attention_mask": mask}
        out = self.sess.run(None, {k: v for k, v in feed.items() if k in self.inputs})
        names = [o.name for o in self.sess.get_outputs()]
        logits = out[names.index("logits")][0]            # (patches, phrases)
        pred = out[names.index("pred_boxes")][0]          # (patches, 4) cx, cy, w, h
        score = 1 / (1 + np.exp(-logits.max(axis=1)))
        order = np.argsort(-score)[:10]
        res = []
        for i in order:
            cx, cy, w, h = pred[i]
            res.append((float(score[i]), (max(cx - w / 2, 0), max(cy - h / 2, 0), min(cx + w / 2, 1),
                                          min(cy + h / 2, 1))))
        return res

    def crop_box(self, path, obj):
        """Where to crop for `obj`, or None to keep the whole picture."""
        found = self.boxes(path, [f"a photo of a {obj}", f"a {obj}"])
        if not found or found[0][0] < MIN_SCORE:
            return None
        top = found[0][0]
        keep = [b for s, b in found if s >= max(MIN_SCORE, 0.5 * top)]
        x0, y0 = min(b[0] for b in keep), min(b[1] for b in keep)
        x1, y1 = max(b[2] for b in keep), max(b[3] for b in keep)
        if (x1 - x0) * (y1 - y0) > FILL_KEEP:
            return None
        if (x1 - x0) * (y1 - y0) < MIN_AREA:     # a tiny product in a big scene: a crop would be blurry
            return None
        mx, my = (x1 - x0) * MARGIN + 0.02, (y1 - y0) * MARGIN + 0.02
        box = (max(x0 - mx, 0), max(y0 - my, 0), min(x1 + mx, 1), min(y1 + my, 1))
        return tuple(round(float(v), 4) for v in box)


def crop_all(paths, objects, log=print, progress=None, limit=80):
    """{path: "x0,y0,x1,y1"} for pictures worth cropping (only the first `limit`)."""
    out = {}
    if not objects or not paths:
        return out
    c = Cropper()
    try:
        for i, p in enumerate(paths[:limit]):
            try:
                b = c.crop_box(p, objects[0])
                if b:
                    out[p] = ",".join(map(str, b))
            except Exception as e:
                log(f"(crop skipped for one picture: {e})")
            if progress:
                progress(i + 1, min(len(paths), limit))
    finally:
        del c
        gc.collect()
    return out


def apply(img: Image.Image, box: str | None, min_px: int = 80) -> Image.Image:
    """Crop a PIL image by a stored box string; the whole image if there is none."""
    if not box or not isinstance(box, str):
        return img
    try:
        x0, y0, x1, y1 = map(float, box.split(","))
    except ValueError:
        return img
    W, H = img.size
    l, t, r, b = int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)
    if r - l < min_px or b - t < min_px:
        return img
    return img.crop((l, t, r, b))
