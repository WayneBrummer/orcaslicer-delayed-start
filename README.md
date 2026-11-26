## Delayed Start

Start a print at a set time, or after a delay. Send the print now and the printer waits with its heaters off. At the chosen time it runs its normal start sequence and prints. The printer screen counts down the wait.

### What it does

- **Delay by**: wait a number of hours and minutes, up to 48 hours.
- **Start at**: start at a clock time, such as 02:00 or 22:00. If that time has already passed today, it means tomorrow.
- The printer's remaining time counts down during the wait.
- **Orca does not need to stay open.** The wait is part of the print file, so you can close Orca and shut down your computer after sending.
- **Switch back to Off after the print is sent** (optional), so the next print isn't delayed by accident.

### How to start

1. Subscribe, then in OrcaSlicer open **Plugins**, click **Refresh** and tick **Activate** on Delayed Start.
2. Add the wait step to your process preset once: **Process → Others → Slicing Pipeline → Add plugin → Delayed Start Wait**. Save the preset. On a system preset, Orca saves it as a user preset. If you don't see Slicing Pipeline, switch the process settings to Advanced or Expert mode.
3. Open the **Delayed Start** tab, choose **Delay by** or **Start at**, and click **Save**.
4. Slice, then send the print right away.

### Good to know

- **The wait is measured from when you slice**, not when you send. Slice just before sending. If you change something and re-slice, the wait is worked out again.
- **The heaters are off during the wait.** To cancel, stop the print on the printer or in your printer app.
- The plugin puts `M400 S60` wait lines (one per minute) and `M73` countdown lines right after `; EXECUTABLE_BLOCK_START`, or before the first G-code command in files without that marker. Nothing else in the file changes. A file is only edited once, even if Orca processes it twice.
- Tested on a **Bambu Lab X1 Carbon** with OrcaSlicer 2.5.2 on Linux. Other printers whose firmware supports `M400 S` (wait, in seconds) should work, but are untested. Please comment with your results.
- No network access and no extra permissions. It only edits the G-code file Orca hands it and keeps its settings in its own data folder.

### Source and license

MIT License. Source code, tests and issues: https://github.com/WayneBrummer/orcaslicer-delayed-start
