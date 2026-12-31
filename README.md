<img width="904" height="990" alt="Screenshot 2026-10-19 211914" src="https://github.com/user-attachments/assets/2721049f-79dd-498c-abb4-3f830a7fe667" />
# Docking Bay UI

Docking Bay UI is an EDMC plugin. It rearranges the blocks in EDMC's main window, hides blocks you do not want, and controls the window's text colors and opacity. Layout, visibility, colors, and opacity are saved and come back the next time EDMC starts.

## Download

**[Download Docking Bay UI 1.6.0](https://github.com/Duceowen/Docking_Bay_UI/releases/download/1.6.0/Docking_Bay_UI.zip)** (zip) - [all releases](https://github.com/Duceowen/Docking_Bay_UI/releases)

1. Download the zip and unzip it
2. Copy the `Docking_Bay_UI` folder into your EDMC `plugins` directory:
   - Windows: `%LOCALAPPDATA%\EDMarketConnector\plugins`
   - Mac: `~/Library/Application Support/EDMarketConnector/plugins`
   - Linux: `$XDG_DATA_HOME/EDMarketConnector/plugins` (or `~/.local/share/EDMarketConnector/plugins`)
3. Restart EDMC

Install it, then restart EDMC once so the plugin loads. After that the main window shows an **Edit layout** button on the Update line, at the left (you can move that line), and File > Settings has a **Docking Bay UI** tab. The Edit layout button uses `outfitting.png` next to the plugin files.

## Edit layout

**Edit layout** turns on edit mode and opens a small window beside the main window. In it you can switch the **Enhanced commander panel** and **Side by side** on or off, click a hidden add-on to bring it back, and use **Reset layout**. **Done**, or the X, saves the layout and turns edit mode off.

In edit mode only, every block gets a contrasting title bar with a drag grip and a hide control (the eye) on its right. The **Edit layout + Update** bar has no eye, so the Edit layout button can always be reached. Outside edit mode the main window looks like a normal EDMC window: no title bars, no eyes. The window grows to fit the bars while editing and shrinks back when you finish.

## Rearrange the window

Drag a block by its **title bar** and drop it onto another block. The block you drag takes that block's spot, and the block below it is pushed down one, so the rest of the order shifts down to make room. A drop that lands on the same block, or on empty space, leaves the order alone. As you drag, a highlight shows the block the drop will land on.

The Edit layout button, the Update button and the status line are one block, **Edit layout + Update**. Drag its bar to move all three together, to any spot or to either side.

Until you drag for the first time, short single-line blocks (for example a one-line status add-on) sink to the bottom of the list in alphabetical order. Once you drag a block, your order wins and that automatic sorting stops. **Reset layout** brings the automatic sorting back, returns to one column, and turns the commander panel off.

A newly installed plugin appears below your other plugins, above the Update and Status rows.

The layout is saved the moment you drop, and **Done** saves it again.

## Side by side

**Side by side** in the Edit layout window splits the window into a left and a right side. Each side stacks on its own, so a tall plugin on one side leaves no gaps on the other. Clear it to go back. One column is the default.

- The first time you switch, taller plugins, and plugins that are empty at that moment, go to the right. One-line plugins stay on the left.
- Drag a block onto a block on the other side to move it there, or drop it on **Drop here** to put it at the bottom of that side.
- The right side closes while its plugins have nothing to show, and opens again when one of them does.
- On Windows, with the Dark or Transparent theme, the empty corner under the shorter side is cut off the window, so it can be an L shape. You can see and click what is behind it. While editing, the window is a full rectangle.
- The right side is at least as wide as the left, and the sides keep their width while plugins change their text.

## Hide blocks

Use the **eye** on a block while editing to hide it. Hidden blocks show up in the Edit layout window. Click one to bring it back. The settings tab lists the same blocks under **Show in the main window**: clear a box to hide a block, tick it to show it again.

Hiding puts the widget back the way EDMC built it, and showing it returns it to the same parent. The commander lines (Cmdr, Ship, Suit, System, Station) are one block named **Commander**, so one hide control moves them all together. **Rescan add-ons** looks again for plugin frames that appeared after startup.

## Enhanced commander panel

An optional panel that replaces the Commander block and the Edit layout, Update and status lines. It is off by default. Turn it on with **Enhanced commander panel**, at the top of the Edit layout window or of the Docking Bay UI tab in File > Settings.

- Your name, combat rank, ship and suit, with a turning flight suit helmet. On foot, the helmet becomes rifles (Dominator), a cutter (Maverick) or a plant (Artemis). Click it, or **Edit layout**, to edit the layout.
- Your system, with a copy button, and your station. The ship, system and station open the same links and right-click menu as EDMC's own lines.
- Your Pilots' Federation bounty and the game's law icons: local faction, local power, Pilots' Federation, illegal cargo and illegal passengers. Rings fill by crime level. Point at an icon to read what it means.
- Where your carrier is, and your squadron's carrier if you have one, with a copy button and a countdown for a planned jump.
- While you are under attack: your target's name, rank, ship, legal status, bounty, power and squadron.

The game does not share crime levels or a running total, so the panel adds up the crimes in your journal since 9 December 2026. The levels are worked out from the amounts. Notoriety is not shown, because the game does not share it. The running total is kept in `commander.json` in the plugin folder. The panel only reads the journal and sends nothing anywhere.

Under the same setting you can switch the animations off, use a white helmet, or use your own picture.

## Settings tab

**Docking Bay UI** in File > Settings has these parts:

- **Commander panel** - the enhanced commander panel and its options.
- **Show in the main window** - clear a box to hide a block.
- **Colors** - the theme, **Normal text** and **Highlighted text**. Click a sample to open a color chooser. **Apply colors** repaints the main window, and **Default colors** goes back to `#ff8000` and white. A theme change is applied when you press **OK**.
- **Window opacity** - from 15 to 100. 100 is solid. The value is also written to EDMC's own transparency setting.
- **Layout** - **Reset layout** restores the stock order and shows every block, and leaves the colors alone. **Rescan add-ons** looks for plugins that appeared after startup.

The tab scrolls when the Settings window is too short to show it all, so the dialog's **OK** button stays on screen.

## What the plugin protects

- The window never narrows below the width EDMC needed at startup, so hiding add-ons cannot clip the info line. Blocks grow horizontally but not vertically.
- The green separators EDMC draws between plugins stay hidden.
- Core widgets (commander, ship, suit, system, station, Update, status) are never moved to a new parent. Only their grid cell changes, so other plugins and the theme keep working.
- The menu stays on the top row, so the window keeps its title bar and close button.

## Notes

- EDMC must be restarted once after the plugin is installed.
- The Update row and the settings edit buttons follow EDMC's theme, so they match the rest of the window.

## License

Docking Bay UI is released under the GNU General Public License v2.0 or later. See `LICENSE`.

