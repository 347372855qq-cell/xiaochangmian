# Brand assets — 小场面

Single source of truth for the supplied 3D loop logo, generated marks and app icons.

## Source

| File | Note |
|---|---|
| `source/youpu-logo.png` | 上一版用户源图，保留归档 |
| `source/xiaochangmian-logo-20261118.png` | 当前用户源图，2048×2048 RGBA，tracked unchanged |

## Generated marks

| Asset | Size / use |
|---|---|
| `web/assets/brand/logo-40.webp` | transparent header/share mark, 1× |
| `web/assets/brand/logo-96.webp` | transparent header, 2× `srcset`; canonical `S4 LOGO_MARK` |
| `web/assets/brand/logo-192.webp` | brand-page hero / large mark |
| `web/assets/brand/logo-512.webp` | export/OG-scale mark |
| `web/assets/brand/manifest.json` | source SHA-256, output dimensions/bytes/purpose |

## App icons / favicon

| Asset | Note |
|---|---|
| `web/icon-192.png` | exactly 192×192, paper tile + logo inset |
| `web/icon-512.png` | exactly 512×512, same construction |
| `web/favicon.ico` | 16/32/64/128/256, generated natively at each size |
| `web/favicon-20261112.ico` | versioned copy used by pages to bypass Edge's favicon cache |
| `web/youpu-app-icon.ico` | 16/32/48/64/128 BMP frames for Windows shortcut icons |

The tile exists for favicon/taskbar legibility; the in-app header uses the transparent mark.

## Windows desktop shortcut

Windows Shell can show a generic shortcut icon when the `.ico` lives under the redirected
`Documents` tree (observed on this machine even though the icon itself is valid). The durable
fix is to copy the icon to `%LOCALAPPDATA%\Youpu\app-icon.ico` and point the shortcut there:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_desktop_shortcut.ps1
```

If Explorer still shows the old cached icon, press F5 on the desktop or restart Explorer once.

## Build

```powershell
python tools\build_brand_assets.py
```

Deterministic, Pillow only, no network. `make_icons.py` in this folder is a compatibility
wrapper for the old command. Generated files are committed; the source is committed.

## Rules

- Do not stretch or recolour the supplied logo; preserve its alpha and aspect ratio.
- Do not place it on a competing saturated background; paper/ink surfaces only.
- Use the 96 WebP for headers, 192 for hero; do not ship the 2 MB source to the page.
- Do not claim trademark clearance; `小场面` has a pre-launch search gate (fallback `小场面`).
- Edge caches favicons aggressively; a fresh app window may be needed after regeneration.
