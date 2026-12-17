"""The stage plate the agent's stage view draws: a unit box as a binary glTF (GLB).

The box spans x and y from 0 to 1 and z from -1 to 0: its top at z = 0. The view scales and places
it under a `Transform` (`newswitch.infra.stage_view.plate_matrix`), so one asset serves every
stage. It is written here, with no 3D library, and shipped as `PLATE_FILE`, registered as the
app's asset ``stage_plate``; ``python -m newswitch.infra.ui.plate`` writes it again (a test holds
the file to what this writes).
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

#: Where the plate is shipped, registered as the asset ``stage_plate`` (``app.py``).
PLATE_FILE = Path(__file__).parent / "assets" / "stage-plate.glb"

#: The plate's colour, linear RGBA: a light grey, the base colour of a matte anodised plate.
PLATE_COLOR = (0.55, 0.57, 0.6, 1.0)

#: Each face of the unit box: its normal, and its corners counter-clockwise seen from outside.
_FACES = (
    ((0, 0, 1), ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))),
    ((0, 0, -1), ((0, 0, -1), (0, 1, -1), (1, 1, -1), (1, 0, -1))),
    ((1, 0, 0), ((1, 0, -1), (1, 1, -1), (1, 1, 0), (1, 0, 0))),
    ((-1, 0, 0), ((0, 0, -1), (0, 0, 0), (0, 1, 0), (0, 1, -1))),
    ((0, 1, 0), ((0, 1, -1), (0, 1, 0), (1, 1, 0), (1, 1, -1))),
    ((0, -1, 0), ((0, 0, -1), (1, 0, -1), (1, 0, 0), (0, 0, 0))),
)

_FLOAT = 5126
_UNSIGNED_SHORT = 5123
_ARRAY_BUFFER = 34962
_ELEMENT_ARRAY_BUFFER = 34963


def _padded(data: bytes, fill: bytes) -> bytes:
    """`data` filled up to a multiple of four bytes, as GLB chunks are."""
    return data + fill * (-len(data) % 4)


def plate_glb() -> bytes:
    """The unit plate as a GLB: one mesh of six flat faces, its normals, one grey material."""
    positions: list[float] = []
    normals: list[float] = []
    indices: list[int] = []
    for normal, corners in _FACES:
        first = len(positions) // 3
        for corner in corners:
            positions.extend(float(c) for c in corner)
            normals.extend(float(n) for n in normal)
        indices.extend(first + i for i in (0, 1, 2, 0, 2, 3))

    position_bytes = struct.pack(f"<{len(positions)}f", *positions)
    normal_bytes = struct.pack(f"<{len(normals)}f", *normals)
    index_bytes = _padded(struct.pack(f"<{len(indices)}H", *indices), b"\x00")
    binary = position_bytes + normal_bytes + index_bytes
    vertices = len(positions) // 3

    gltf = {
        "asset": {"version": "2.0", "generator": "newswitch stage plate"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "plate", "mesh": 0}],
        "meshes": [
            {
                "name": "plate",
                "primitives": [
                    {"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "material": 0}
                ],
            }
        ],
        "materials": [
            {
                "name": "plate",
                "doubleSided": True,
                "pbrMetallicRoughness": {
                    "baseColorFactor": list(PLATE_COLOR),
                    "metallicFactor": 0.2,
                    "roughnessFactor": 0.8,
                },
            }
        ],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {
                "buffer": 0,
                "byteOffset": 0,
                "byteLength": len(position_bytes),
                "target": _ARRAY_BUFFER,
            },
            {
                "buffer": 0,
                "byteOffset": len(position_bytes),
                "byteLength": len(normal_bytes),
                "target": _ARRAY_BUFFER,
            },
            {
                "buffer": 0,
                "byteOffset": len(position_bytes) + len(normal_bytes),
                "byteLength": len(indices) * 2,
                "target": _ELEMENT_ARRAY_BUFFER,
            },
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": _FLOAT,
                "count": vertices,
                "type": "VEC3",
                "min": [0.0, 0.0, -1.0],
                "max": [1.0, 1.0, 0.0],
            },
            {"bufferView": 1, "componentType": _FLOAT, "count": vertices, "type": "VEC3"},
            {
                "bufferView": 2,
                "componentType": _UNSIGNED_SHORT,
                "count": len(indices),
                "type": "SCALAR",
            },
        ],
    }
    json_chunk = _padded(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    chunks = (
        struct.pack("<I4s", len(json_chunk), b"JSON")
        + json_chunk
        + struct.pack("<I4s", len(binary), b"BIN\x00")
        + binary
    )
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


if __name__ == "__main__":
    PLATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    PLATE_FILE.write_bytes(plate_glb())
    print(f"wrote {PLATE_FILE} ({PLATE_FILE.stat().st_size} bytes)")  # noqa: T201 - a command
