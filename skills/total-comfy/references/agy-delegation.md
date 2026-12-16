# Indirect API Fallback — Google Nano Banana (`agy`) / GPT Image via `herdr`

Use this fallback **only** when local ComfyUI (`$env:COMFY_URL`) is unavailable (or after two local failures) **and** the user has explicitly approved using the `agy` paid/indirect route in Stage 0.

---

## 1. Invocation Procedure (`HERDR_ENV=1`)

When spawning `agy` inside a `herdr` workspace, create a dedicated worker tab (do not split the root user shell pane):

```powershell
$tab = herdr tab create --workspace "$env:HERDR_WORKSPACE_ID" --label "img-worker" --cwd <work_dir> --no-focus | ConvertFrom-Json
$paneId = $tab.result.root_pane.pane_id
herdr agent start imgworker --kind agy --pane $paneId --timeout 60000
herdr agent prompt imgworker $prompt --wait --timeout 600000
```

### Operational Safeguards
1. **Do Not Pass `--dangerously-skip-permissions`**: Start with default permissions and handle trust/write prompts via `herdr pane read <paneId> --source visible` and `herdr agent send-keys imgworker enter`.
2. **Verify File Existence on Disk**: `agy`'s internal image generation sub-agent writes files asynchronously. Even after `--wait` returns, poll until the target `.png` files exist on disk and inspect them via `read` before closing the worker tab (`herdr tab close <tab_id>`).

---

## 2. Prompt Templates for `agy`

### A. 3D Master Design Sheet (`sheet_ortho_a.png`, `sheet_ortho_b.png`, `sheet_diag4.png`, `sheet_closeups.png`)
Request each grid sheet as a separate `2048px` file so every cell stays `>=1024×1024 px`:
- `sheet_ortho_a.png` (`2048×2048`, 2×2: `FRONT`, `BACK`, `LEFT`, `RIGHT`)
- `sheet_ortho_b.png` (`2048×1024`, 2×1: `TOP`, `BOTTOM`, asset front pointing down)
- `sheet_diag4.png` (`2048×2048`, 2×2: `FRONT-LEFT`, `FRONT-RIGHT`, `BACK-LEFT`, `BACK-RIGHT`)
- `sheet_closeups.png` (`2048×2048`, 2×2: 4 occluded/high-detail regions from `plan.md`)

### B. VFX Main Frame Target Sequence (`mf_1_cast.png` .. `mf_#_aftermath.png`)
Include an identical **Common Camera & Stage** header across all Main Frames (fixed camera angle, dark matte floor, scale dummy silhouette, no UI/HUD/text) and describe the specific physical/magical causal phenomenon for each frame (`Cast`, `Active`, `Impact`, `Aftermath`).

### C. VFX Grayscale Alpha Mask (`assets/T_<Name>.png`)
Request a flat 2D orthographic grayscale luminance mask on a pure pitch-black (`#000000`) background with a 15% black vignette margin around all four borders, then post-process with a 5% border falloff in Python/PIL so border alpha is strictly `0.0`.
