# Docking Bay UI

**[Download the latest release](https://github.com/Duceowen/Docking_Bay_UI/releases/latest/download/Docking_Bay_UI.zip)**

Make the EDMC window yours: drag plugins around, hide the ones you don't need, put them side by side, and change the colors. A plugin for [EDMC](https://github.com/EDCD/EDMarketConnector).

![EDMC side by side with the commander panel](docs/window.png)

*Shown with Side-Kick, Salty, Kill Spots and Beep Beep. Made-up commander.*

## Install

1. **[Download the zip](https://github.com/Duceowen/Docking_Bay_UI/releases/latest/download/Docking_Bay_UI.zip)** and open it.
2. In EDMC, go to **File > Settings > Plugins** and click **Open** to see your plugins folder.
3. Drag the `Docking_Bay_UI` folder from the zip into it. Updating? Do the same and let it replace the files.
4. Restart EDMC.

After that, Docking Bay UI offers new versions by itself when EDMC starts. It asks before installing, and your layout and other saved files stay put.

Want everything at once? Get the **[EDMC Megapack](https://github.com/Duceowen/EDMC-Megapack)**: this plugin and four more in one download.

## Using it

Press **Edit layout** in the EDMC window. Every plugin gets a bar:

- **Drag a bar** to move that plugin.
- **Click the eye** to hide it. Click its name in the small window to bring it back.
- **Side by side** splits the window in two.
- **Done** saves. **Reset layout** puts everything back.

![Editing the layout](docs/edit.png)

Colors and window opacity are in **File > Settings > Docking Bay UI**.

## Enhanced commander panel

Optional, and off at first. Turn it on in **Edit layout**. It replaces EDMC's commander lines with:

- your name, rank, ship and suit, with a flight helmet that changes on foot
- your system and station, with a copy button
- your Pilots' Federation bounty and the game's law icons. Point at one to read it
- where your carrier is, with a countdown for a planned jump
- who you are fighting, while you are under attack

It only reads your game journal and sends nothing anywhere.

<details>
<summary><b>More details</b></summary>

- **Bounties** are added up from your journal since 9 December 2026, because the game never shares a total. Notoriety is not shown for the same reason.
- **New plugins** appear below your others. Until your first drag, one-line plugins sink to the bottom by themselves.
- **Side by side**: the right side closes while its plugins have nothing to show. On Windows with the Dark or Transparent theme, the empty corner is cut off, so you can see and click what is behind it.
- **A plugin is missing from the list?** Use **Rescan add-ons** in the settings tab.
- **Panel options**: turn off the animations, use a white helmet, or use your own picture.
- The window never gets narrower than EDMC needs, and **Edit layout** can't be hidden.

</details>

## License

[GNU GPL v2](LICENSE) or later.
