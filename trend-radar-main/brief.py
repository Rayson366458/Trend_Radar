"""Optional: Claude looks at a few representative images per theme and writes
a short trend brief. Needs ANTHROPIC_API_KEY (pay-per-use API, separate from a
Claude.ai subscription)."""
import base64
import io
import json

from PIL import Image

PROMPT = """You are a {role}. The user searched for "{topic}" {subject}.
Below are {n} visual themes found automatically in recent images from
Google Images and design/packaging magazine feeds. For each theme you get its
auto-generated label, size and sources, then up to 4 example images.

Write a concise trend brief in Markdown:
1. A 2-3 sentence overview of what "{topic}" {subject} looks like right now.
2. For each theme that is genuinely {subject}: a short evocative name, the typical
   forms/pieces, colours, materials and finishes, graphic style and motifs, and a
   confidence (high/medium/low) based on size and how many different sources show it.
3. Say plainly if a theme looks like noise, off-topic, or not {subject}.
4. End with "Watch list": 3 bullet points on what seems to be rising.
Do not invent brand names or statistics you cannot see."""


def _b64(path: str, side: int = 512) -> str:
    im = Image.open(path).convert("RGB")
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


def write_brief(topic: str, theme_list: list[dict], api_key: str, model: str,
                max_themes: int = 8, imgs_per_theme: int = 4, mode: str = "Product design") -> str:
    from config import MODES
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    themes = theme_list[:max_themes]
    content = [{"type": "text", "text": PROMPT.format(topic=topic, n=len(themes), role=MODES[mode]["brief_role"], subject=MODES[mode]["subject"])}]
    for t in themes:
        meta = {k: t[k] for k in ("name", "size", "share", "sources", "sites", "facets")}
        content.append({"type": "text", "text": f"\n### Theme {t['theme']}\n{json.dumps(meta)}"})
        for p in t["rep_paths"][:imgs_per_theme]:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg", "data": _b64(p)}})
    msg = client.messages.create(model=model, max_tokens=2500,
                                 messages=[{"role": "user", "content": content}])
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
