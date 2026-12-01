# Help screenshots

Place PNG screenshots in this folder using the filenames below. Use sample log messages and exclude credentials or private data.

Each screenshot slot in `../help.html` is a table with an `id` and a `data-image` attribute. Replace the entire placeholder table with an image and caption when its screenshot is ready. Relative image paths work in the application and when opening the HTML file directly.

```html
<p><img src="help-images/socket-preferences.png" width="640" alt="Socket preferences showing listener address, port and protocol."></p>
<p><em>Socket listener settings.</em></p>
```

Keep descriptive alternative text and set a display width that fits the help window; the example uses 640 pixels. Preserve each section heading and anchor so Contents and README links continue to work. The packaging recipe includes this folder automatically.

| Filename | Section | Capture |
| --- | --- | --- |
| `socket-preferences.png` | Start and stop receiving | Socket preferences with listener address, port and protocol visible. |
| `socket-file-panels.png` | Socket and file panels | All clients, an individual client tab and an opened log file together. |
| `search.png` | Search | Search field, match-case option, navigation buttons and highlighted matches. |
| `filters.png` | Filter messages | Severity menu with multiple selections and the resulting filtered messages. |
| `open-log-file.png` | Open and close a log file | Loaded file panel with its filename and any preview-limit or progress information. |
| `merge-log-files.png` | Merge two log files | Both source previews and the Merge button. |
| `appearance-preferences.png` | Appearance and saved logs | Appearance and Startup tab with fonts, display limit and text wrapping. |
| `file-logging-preferences.png` | Appearance and saved logs | Files tab with output folder, combined or per-client files and rotation settings. |
| `log-format-preferences.png` | Appearance and saved logs | Log Format tab with timestamp options and the saved-message preview. |
| `errors-status.png` | Errors and application information | An actionable example error above the panes and the application status bar. |
