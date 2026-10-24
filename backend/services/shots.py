"""Camera angle & movement control per scene (roadmap #7, after OpenArt's camera-angle presets).

Each script chunk may carry
  "shot"   — framing/angle of the STILL (SHOTS); prefixed to the image prompt of every image path
  "camera" — movement of the CLIP (CAMERAS); Ken Burns / parallax implement the 2-D subset, AI clip models get the text.
The script writer picks both; the owner overrides them per scene in the director panel.
"""
import re

SHOTS = {
    "wide": "Wide establishing shot, figures small in a vast setting",
    "full": "Full shot, every figure visible head to toe",
    "medium": "Medium shot, figures framed from the waist up",
    "close": "Close-up on the main character's face and expression",
    "extreme_close": "Extreme close-up on one telling detail",
    "low_angle": "Low-angle shot, camera close to the ground looking up at the scene",
    "high_angle": "High-angle shot looking down on the scene",
    "over_shoulder": "Over-the-shoulder shot from behind one figure towards the other",
    "birds_eye": "Bird's-eye view straight down from above",
    "dutch": "Dutch angle, tilted horizon for tension",
}

SHOT_KEYS = list(SHOTS)

# movement → (clip-model wording, Ken Burns/parallax fallback)
CAMERAS = {
    "zoom_in": ("a steady cinematic push-in", "zoom_in"),
    "zoom_out": ("a steady pull-back", "zoom_out"),
    "pan_left": ("a smooth pan to the left", "pan_left"),
    "pan_right": ("a smooth pan to the right", "pan_right"),
    "tilt_up": ("a smooth tilt upward", "tilt_up"),
    "tilt_down": ("a smooth tilt downward", "tilt_down"),
    "orbit": ("a slow arc orbiting around the main figure", "zoom_in"),
    "crane_up": ("a rising crane move lifting above the scene", "tilt_up"),
    "dolly_follow": ("a dolly move following the main figure's action", "zoom_in"),
    "handheld": ("a subtle handheld documentary feel", "static"),
    "static": ("a locked-off camera", "static"),
}
CAMERA_KEYS = list(CAMERAS)
# cameras that can reveal space outside the approved still (new people/props appear at the edge on strong clip models)
REVEALING = {"pan_left", "pan_right", "zoom_out", "tilt_up", "tilt_down", "orbit", "crane_up", "dolly_follow"}


def shot_text(chunk: dict) -> str:
    s = SHOTS.get(str(chunk.get("shot") or "").strip())
    return f"{s}. " if s else ""


def with_shot(chunk: dict, prompt: str) -> str:
    """Image prompt with the scene's framing first (models weight the opening words most)."""
    prompt = neutral_framing(prompt)
    if chunk.get("frame_text") and chunk.get("image_prompt"):
        # the frame text names its own framing; the generic prefix ("figures small in a vast setting", "the main
        # character's face") contradicted it and invited extra people / collages (bench 2026-10-24)
        return prompt
    return f"{shot_text(chunk)}{prompt}" if shot_text(chunk) and not prompt.startswith(shot_text(chunk)) else prompt


def neutral_framing(text: str) -> str:
    """Camera wording carries no pose: "heroic and towering" / "X towering in the moment of action" (older scripts)
    contradicted a staged "kneeling" and the model drew the character twice, standing and kneeling (2026-10-22)."""
    text = re.sub(r"\s*towering(?= in the moment of action)", "", str(text or ""))
    return text.replace("looking up at the figures, heroic and towering", "camera close to the ground looking up at the scene")


def kenburns(camera: str) -> str:
    return CAMERAS.get(camera or "", ("", "zoom_in"))[1]


def clip_wording(camera: str) -> str:
    return CAMERAS.get(camera or "", ("a slow, gentle camera drift", ""))[0]


def prompt_menu() -> str:
    """Field spec for the script writer."""
    return (f'"shot" ({"|".join(SHOTS)}) — vary framing across scenes: wide to establish, close-up for emotion, '
            f'low-angle for power, high-angle for vulnerability),\n'
            f'    "camera" ({"|".join(CAMERAS)})')
