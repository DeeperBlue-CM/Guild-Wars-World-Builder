"""An original synthetic survey. No game files, player data or network access."""

from hashlib import sha256
import json
from math import cos, exp, pi, sin
from pathlib import Path
import tempfile

from WorldBuilder.gwwb_world.atlas import build_board, _write
from WorldBuilder.gwwb_world.kryta_export import TARGET
from WorldBuilder.gwwb_world.visit import encode_visit


def height(x, y):
    hills = [(-530, 410, 260, 360), (650, 310, 260, 325), (450, -490, 190, 310),
             (-590, -450, 180, 245), (170, 95, 220, 95)]
    z = sum(h * exp(-((x - a)**2 + (y - b)**2) / w**2) for a, b, w, h in hills)
    stream = x - 116 * sin(y / 152) - 0.19 * y
    noise = 13*sin(x/71 + y/29) + 10*cos(x/32 - y/46) + 17*sin(y/83 + x/41)
    return round(z + noise + 65 - 174*exp(-(stream / (86 + 16*cos(y/63)))**2), 1)


def survey():
    # Original synthetic geometry in GWMB's exported x / height / z layout.
    vertices = [dict(pos=dict(x=x, y=height(x,y), z=y)) for y in range(-768, 769, 24)
                for x in range(-1152, 1153, 24)]
    indices = []
    for row in range(64):
        for col in range(96):
            i = row * 97 + col
            indices.extend((i, i+1, i+97, i+1, i+98, i+97))
    return dict(filehash=987654, min_x=-1152, min_z=-768, max_x=1152, max_z=768,
                terrain=dict(width=97, height=65, vertices=vertices, indices=indices))


def obs(local, model, x, y, ref=None):
    return dict(local_id=local, model_id=model, x=round(x, 2), y=round(y, 2),
                z=height(x, y), plane=0, dialogue_ref=ref)


def sample(ms, rows, state="active", dialogue=None):
    return dict(t_ms=ms, observations=rows, quests=[dict(id=81, state=state)], dialogue=dialogue)


def demo_records():
    jobs = {}
    tracks = []
    for i in range(49):
        a = i * pi / 12
        x, y = -405 + 305*cos(a) + 35*sin(3*a), 50 + 217*sin(a)
        rows = [obs(1, 501, x, y), obs(2, 502, 306, 218),
                obs(3, 503, 680, -155), obs(4, 504, -540, -341)]
        tracks.append(sample(i * 500, rows))
    jobs[12, "npc", 1, 1] = tracks
    jobs[12, "npc", 2, 1] = [sample(0, [obs(2, 502, 306, 218), obs(3, 503, 680, -155),
                                     obs(4, 504, -540, -341)], "completed")]
    for slot in (1, 2):
        frames = []
        for i in range(17):
            enemies = [obs(1, 801, 215 + 8*i, -140 - i*4)]
            if i >= 4:
                enemies += [obs(j+2, 802 + j, 360 + (slot-1)*18 + j*44, 80 - j*38 + i*6)
                            for j in range(3)]
            frames.append(sample(i * 500, enemies))
        jobs[12, "enemy", 1, slot] = frames
    start = dict(id=30, text="Le chenal est bas. Par quel chemin veux-tu passer ?",
                 choices=[dict(id=1, text="Suivre la rive nord"), dict(id=2, text="Traverser au gué")],
                 selected=1)
    end = dict(id=31, text="Longe les bornes bleues jusqu’au belvédère.", choices=[], selected=None)
    jobs[12, "dialogue", 1, 1] = [
        sample(i * 1500, [obs(1, 502, 306, 218, node["id"])], dialogue=node)
        for i, node in enumerate((start, end, dict(start, selected=None), end))]
    jobs[12, "gadget", 1, 1] = [dict(t_ms=0, observations=[obs(1, 7, 186, -322)])]
    jobs[13, "npc", 1, 1] = [
        sample(0, [dict(obs(1, 77, 65, 20), z=None, plane=None)], "unknown"),
        sample(4500, [obs(2, 78, -150, 252)], "unknown")]
    return {k: encode_visit(k, "synthetic", frames[-1]["t_ms"], frames) for k, frames in jobs.items()}


def demo_review(gadget):
    # Synthetic test decision only. No human or server approval is implied.
    return dict(version=1, target=dict(TARGET), map_id=12, context=1, source="synthetic",
                reviewer=1, revision=1, approved=True,
                ranges=dict(living=10, gadget=20, ground_item=30, map_object=40),
                definitions=[], gadget_models=[dict(model=7, message="0x0108", dword1=None,
                dword2=None, byte=None, name=None, recorded="SYN-01")],
                placements=[dict(approved=True, visit=sha256(gadget).hexdigest(), sample=0,
                local_id=1, observed_model=7, agent=dict(kind="gadget", recorded_agent=1,
                recorded_seq=1, what="SYN-01", direction=[1, 0], load_phase="before_player",
                model=7, h0027=1, flags=0))])


def create_demo(folder):
    folder = Path(folder)
    jobs = demo_records()
    review = demo_review(jobs[12, "gadget", 1, 1])
    plan = dict(version=1, jobs=[dict(zip(("map_id", "category", "context", "slot"), key))
                                 for key in [*jobs, (13, "dialogue", 1, 1)]])
    _write(folder / "plan.json", json.dumps(plan, indent=2).encode())
    _write(folder / "review.json", json.dumps(review, indent=2).encode())
    for key, data in jobs.items():
        _write(folder / "synthetic" / ("-".join(map(str, key)) + ".json"), data)
    maps = folder / "maps"
    _write(maps / "index.json", b'{"version":1,"maps":[{"map_id":12,"filehash":987654}]}')
    _write(maps / "map_987654.json", json.dumps(survey()).encode())
    payload = build_board(folder, "synthetic", folder / "Atlas.html", review=review, maps=maps)
    result = payload["export"]
    if not result["package"]:
        raise ValueError("Synthetic package unexpectedly excluded")
    _write(folder / "12" / "agents.json", result["package"].encode())
    _write(folder / "report.json", json.dumps(result["report"], indent=2).encode())
    return payload


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2] / ".local"
    root.mkdir(exist_ok=True)
    destination = Path(tempfile.mkdtemp(prefix="atlas-", dir=root))
    info = create_demo(destination)
    print(destination / "Atlas.html")
    print({k:len(v) for k,v in info["analysis"].items() if isinstance(v, list)})
