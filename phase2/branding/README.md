# Boot splash, boot menu and wallpaper pictures

One picture, in one place, for the three things a family sees before the home page (DEV A1, 2026-12-06):
a dark-blue screen with the app icon (`graphics/icon_512px.png`, DEV A3 2026-12-15), **Emergency Info** and the
home page's line "No Internet needed. Everything here runs from the bootable USB flash drive." (DEV A1 2026-12-15) It replaces Linux Mint's logo and wallpaper. It is our own drawing; no Linux Mint
artwork or trademarks are copied.

| File | What it is | Used by `build-mint.sh` as |
|---|---|---|
| `emergency-info.svg` | **The source.** Edit the text or colors here. | (not copied) |
| `render.sh` | Remakes the four PNGs below from the SVG and the app icon `../../graphics/icon_512px.png` (`sudo apt install librsvg2-bin fonts-dejavu-core`). | (not copied) |
| `splash.png` | 1920x1080, with "Starting up. Please wait, this can take a few minutes." | boot splash (Plymouth theme `emergency-info`, in the system and the initrd) |
| `shutdown.png` | 1920x1080, the same without the "Starting up" line | splash while shutting down or restarting |
| `grub-background.png` | 1024x768, title only (the menu sits below it) | boot menu background, `esp/boot/grub/themes/emergency-info/background.png` |
| `wallpaper.png` | 3840x2160, without the "Starting up" line | desktop wallpaper, `/usr/share/backgrounds/emergency-info/wallpaper.png` |
| `grub-theme.txt` | Boot menu layout: menu below the title, white entries, the chosen one yellow on a blue bar, "Starting in N seconds" | `esp/boot/grub/themes/emergency-info/theme.txt` |
| `select_c.png` | The blue bar behind the chosen menu entry (one color) | copied beside `theme.txt` |

## To change the picture

1. Edit `emergency-info.svg` (any SVG editor, or a text editor for the words), then run
   `phase2/branding/render.sh`. Or replace the PNGs with your own pictures of the same names and sizes.
2. Rebuild: `sudo phase2/build-mint.sh --root ~/info-build`, then write the tail again
   (`phase2/write-tail.sh --replace`). Check it in the VM first: `sudo phase2/vm-test.sh --root ~/info-build --early 120`.

The splash and wallpaper fill the screen keeping their shape (edges are cut on screens that are not 16:9), so
keep important things near the middle. The boot menu runs at 1024x768 where the laptop offers that size.

## Where the build wires them in

- Plymouth theme: [`../rootfs/usr/share/plymouth/themes/emergency-info/`](../rootfs/usr/share/plymouth/themes/emergency-info/)
  (a `script` theme that only shows the picture, so it needs no fonts in the initrd). `chroot-setup.sh` makes it
  the default and builds a new initrd for the ISO's kernel, because the splash starts inside the initrd.
- Boot menu: `build-mint.sh` writes the theme lines into `esp/boot/grub/grub.cfg`; if the font or theme cannot
  load, GRUB keeps its plain text menu with the same two entries and the same 3 seconds. `chroot-setup.sh`
  makes the two fonts (`grub-mkfont`, DejaVu Sans 18 and Bold 20).
- Wallpaper: [`../rootfs/etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml`](../rootfs/etc/skel/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml)
  for the live user.
