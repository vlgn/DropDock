# DropDock

**English** · [Русский](README.ru.md) · [Download for Windows, macOS or Linux](https://github.com/vlgn/DropDock/releases/latest)

DropDock downloads files, albums and profiles from sites supported by Cyberdrop-DL, including RedGIFs, Bunkr and GoFile. You can also sort photos and videos and find visual duplicates across folders on your computer.

![DropDock in dark mode showing a download in progress, a queued album and a completed album](https://raw.githubusercontent.com/vlgn/DropDock/main/DropDock.en.png)

## Install

Download the archive for your platform and extract it in full. Each build includes Python, Qt, Cyberdrop-DL, [FFmpeg and FFprobe](https://pypi.org/project/portable-ffmpeg-full/0.5.0/).

- **Windows x64** — open `DropDock.exe` inside the extracted folder.
- **macOS 14 or later** — choose Apple for M-series Macs or Intel for Intel Macs. Move `DropDock.app` to Applications.
- **Linux x64** — run `DropDock` in the extracted folder. The app needs a desktop environment, Qt system libraries including XCB, and glibc 2.34 or later.

When updating, wait for active downloads to finish, quit DropDock and extract the new version into a separate folder. Portable builds store preferences and the queue in your user profile.

Windows and macOS builds are unsigned. Your system may warn about the publisher or block the app. The interface and downloads were tested on Ubuntu. The Windows downloader and file sorting were tested under Wine. Native Windows and macOS launches are unverified.

## Get started

Open the gear icon to switch between **English** and **Русский**. On a fresh install, DropDock uses Russian on Russian-language systems and English elsewhere. Existing profiles keep Russian until you change it. The language and light or dark theme are saved automatically.

Paste one or more links with Ctrl+V or ⌘V, or drag them in from your browser. Choose a destination and file type, then select **Download**. Enter starts the download and Shift+Enter adds a line.

- Click **RedGIFs, Bunkr, GoFile and more** to search supported sites by name or address. RedGIFs accepts individual videos, photos and profiles. Profile links download all accessible posts of the selected type, in HD when available.
- The default destination is **DropDock** in your Downloads folder. Changes apply to new jobs. The folder icon on a download opens its destination.
- Select an album or profile name to open the original link. DropDock may request a queued album title without cookies. When a title is unavailable, the file name or link identifier is shown.
- The queue shows the current step, file, speed and total size when available. Bunkr albums show how many links have been prepared for the selected file type. Progress is based on bytes when all sizes are known. If sizes are missing, files are already on disk or a download fails, the percentage tracks files processed.
- If a file is unavailable, DropDock continues with the remaining files. The summary separates new downloads, files already on disk, skipped items and failed downloads. If a page cannot be opened and its file count is unknown, DropDock reports a link error. Select **Retry** to check the source again and skip recognized files.
- **Pause** holds the current job and the queue behind it. **Resume** continues in the same session. A long pause may cause the server to close the connection.
- Choose **Download now** on a queued album to pause the current one and start the selected album. When it finishes, fails or is stopped, DropDock resumes the most recently interrupted job. A job you paused manually stays paused.
- **Stop** interrupts a job. **Quit** stops active jobs and saves the queue. **Retry** may start a file over. Incomplete `.part` files can remain on disk.

## Repeat downloads

Starting with 1.1.1, DropDock remembers individual files in the download folder you chose. Paste the same album or profile link to check for new files. DropDock still contacts the site to read the listing. It skips recognized files that are still on disk and downloads new or missing items. The queue shows how many files were already on disk.

For Bunkr albums, DropDock checks saved files against the album listing before requesting individual download links. Recognized files with matching sizes need no extra lookup. Files in an album can download in parallel. For Bunkr, the engine downloads one file at a time from each server.

**Sort files** updates this record even when it renames a file to avoid a conflict. Clearing the queue or restarting DropDock keeps the record. Select a different download folder to save another copy.

DropDock checks the local file identity, size and modification time, plus the size reported by the site when available. Moving files outside DropDock, a site changing its links or sorting files before they were recorded can cause repeat downloads. If a site replaces content at the same address without reporting a different size, the change may go undetected. Files sorted before 1.1.1 have no automatic link to their original source.

## Find visual duplicates

Open **Duplicates**, select a folder and choose **Find duplicates**. DropDock scans subfolders locally, including while downloads continue. It skips unfinished `.part` files. The scan does not move or delete files.

Compare photos or frames from the middle of videos side by side in each group. Click a thumbnail to enlarge it. The top bar shows which files will be kept or moved to the trash. Click a file name in the list to open its folder.

Click the video or press **Space** to play or pause. Use the controls below the video to seek or mute audio. Browse copies with the on-screen arrows or the left and right arrow keys. Playback stops when you switch copies or press **Esc** to return to the list.

DropDock compares decoded photos and video frames. Different names, tags and audio tracks are ignored. It can recognize resized and recompressed copies. For long videos it checks duration and samples several points before comparing the video streams. A different encoding may require a full frame comparison, which can take time. **Stop search** cancels the scan.

DropDock checks **Keep** for the highest-resolution file in each group. To break ties it considers format and file size for photos, and the presence of audio, frame rate, bitrate and file size for videos. This is an estimate. Review the selection, especially when videos have different soundtracks. Very small differences may be missed, and heavy compression, cropping or changes in timing can prevent a match.

Check additional files to keep them too. To switch copies, check another file in the same group first. **Move to trash** shows the file count and total size. One click moves unchecked copies from all groups to the system trash. DropDock skips a move if the file or the copy being kept has changed since the scan. **Stop** interrupts the operation. Files already moved stay in the trash.

## Sort local files

Choose **Sort files** in the top bar and select a folder. DropDock scans that folder and its subfolders. Check the counts for each destination before you select **Move files**. Closing the preview leaves everything in place.

Files are moved into **Photos** and **Videos** in the selected folder. This flattens the original album structure. Matching names get a number, such as `lake (1).jpg`. Other files, unfinished `.part` downloads, symbolic links and empty folders stay in place.

**Group videos by duration** creates subfolders for videos up to and including 15 seconds, over 15 through 45 seconds, and over 45 seconds. Videos with unreadable durations go into **Unknown duration**. File extensions identify media types. FFprobe reads durations locally.

Folder names follow the selected language. Changing the language alone leaves your files untouched. Check the preview before sorting again. Files already in the right place are skipped. Turning off duration grouping and confirming the move brings videos back together. **Stop** finishes the current file and leaves previously moved files in place.

## Site access and privacy

For sites that require an account, choose your own Netscape-format cookies file under **Settings**. DropDock applies it to future jobs. Only include cookies for the sites you need. DropDock does not extract cookies from browsers. The interface has no API key or Real-Debrid settings.

Full links, settings and the cookies file path are stored in `queue.json` in your user profile. The usual directories are `~/.local/state/dropdock` on Linux, `%LOCALAPPDATA%\DropDock` on Windows and `~/Library/Application Support/DropDock` on macOS. Remove sensitive links when you no longer need them. **Clear** removes history entries and leaves downloaded files on disk.

The separate `files.sqlite3` index stores local file paths, file attributes and hashed source identifiers. To forget these records, quit DropDock and remove that index from the same directory.

## Engine and compatibility

DropDock uses [Cyberdrop-DL](https://github.com/Cyberdrop-DL/cyberdrop-dl) 10.18.0 via [cyberdrop-dl-patched](https://pypi.org/project/cyberdrop-dl-patched/10.18.0/). The `legacy.py` module supports [older link formats](https://github.com/Jules-WinnfieldX/CyberDropDownloader) for ImageBan, Img.Kiwi, XBunkr, Coomer and Kemono. Those handlers were tested with local page samples. Site changes, retired domains and access restrictions can affect downloads. Only download material you have permission to save.

## Build and test

On Ubuntu 26.04, install Python 3.14, uv, FFmpeg with FFprobe, desktop-file-utils and Xvfb. Run `./install.sh` to install DropDock under `~/.local/share/dropdock` and add it to the application menu.

```sh
uv venv --allow-existing --python /usr/bin/python3 .venv
uv pip sync --python .venv/bin/python requirements.txt
.venv/bin/python -m unittest discover -s tests -v
xvfb-run -a env QT_QPA_PLATFORM=xcb .venv/bin/python tests/window.py -v
```

On Linux, `.venv/bin/python packaging/build.py` builds four archives in `dist/`. It requires tar, zip and network access. To build just one, pass `Windows-x64`, `macOS-Apple`, `macOS-Intel` or `Linux-x64`. Dependencies are pinned in `requirements.txt`.

DropDock is licensed under [GPL-3.0](LICENSE). Third-party licenses are included with the packages in `runtime` and the tools in `app/media`.
