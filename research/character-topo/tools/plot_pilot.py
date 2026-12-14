import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection
import numpy as np


CAMERA = np.array([0.42, -1.0, 0.24])
CAMERA /= np.linalg.norm(CAMERA)
RIGHT = np.cross(np.array([0.0, 0.0, 1.0]), CAMERA)
RIGHT /= np.linalg.norm(RIGHT)
UP = np.cross(CAMERA, RIGHT)
SCREEN = np.column_stack((RIGHT, UP))


def wire(ax, vertices, offsets, faces, weights):
    screen = vertices @ SCREEN
    edges = []
    color = []
    for i, j in zip(offsets[:-1], offsets[1:]):
        ids = faces[i:j]
        xyz = vertices[ids]
        normal = np.cross(xyz[1:-1] - xyz[0], xyz[2:] - xyz[0]).sum(axis=0)
        if normal @ CAMERA <= 0:
            continue
        for a, b in zip(ids, np.roll(ids, -1)):
            edges.append((screen[a], screen[b]))
            color.append('#dc6b29' if (weights[a] + weights[b]) > 0.5 else '#45618b')
    ax.add_collection(LineCollection(edges, colors=color, linewidths=0.32, alpha=0.8))


def plot(root, path):
    paths = sorted(p.parent for p in root.glob('*/input.npz'))
    if not paths:
        raise ValueError('No pilot pairs found')
    fig, axes = plt.subplots(len(paths), 3, squeeze=False, figsize=(11.2, 3.55 * len(paths)))
    fig.patch.set_facecolor('#f5f7fb')
    fig.suptitle('Retopology dataset pilot', fontsize=19, x=0.075, ha='left', fontweight='bold', color='#162d48')
    for folder, row in zip(paths, axes):
        meta = json.loads((folder / 'metadata.json').read_text(encoding='utf-8'))
        with np.load(folder / 'input.npz', allow_pickle=False) as inp, np.load(folder / 'target.npz', allow_pickle=False) as target:
            points, normals, joint = (inp[k] for k in ('points', 'normals', 'joint_center'))
            rest, offsets, faces, poses, weights = (target[k] for k in ('rest_vertices', 'face_offsets', 'face_vertices', 'joint_pose_vertices', 'moving_weights'))
            visible = normals @ CAMERA > 0.1
            row[0].scatter(*(points[visible] @ SCREEN).T, s=0.38, c='#4a7ba3', alpha=0.5, linewidth=0)
            wire(row[1], rest, offsets, faces, weights)
            wire(row[2], poses, offsets, faces, weights)
            bounds = np.concatenate((points, rest, poses)) @ SCREEN
            low, high = bounds.min(axis=0), bounds.max(axis=0)
            low, high = low - 0.045, high + 0.045
            for ax, caption in zip(row, ('Unrigged samples', 'Original topology', 'Synthetic hinge target')):
                ax.set(xlim=(low[0], high[0]), ylim=(low[1], high[1]), aspect='equal')
                ax.axis('off')
                ax.set_title(caption, fontsize=10, color='#28415f', pad=1)
                ax.scatter(*(joint @ SCREEN), c='#c54132', s=29, zorder=4, edgecolors='white', linewidths=0.8)
            row[0].text(0.02, 0.02, folder.name, transform=row[0].transAxes,
                        color='#203856', fontsize=10, fontweight='bold')
            row[2].text(0.96, 0.045, f"{meta['config']['angle_degrees']}° test", transform=row[2].transAxes,
                        ha='right', color='#b65032', fontsize=9)
    fig.tight_layout(rect=(0.02, 0.015, 0.98, 0.95))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        fig.savefig(stream, format='png', dpi=140, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('pilot_folder', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    plot(args.pilot_folder, args.output)
