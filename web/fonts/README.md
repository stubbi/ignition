# Fonts

Served from this site so that pages load nothing from other origins.

| Family | Files | Source | Licence |
| --- | --- | --- | --- |
| Archivo (display) | `Archivo-*.woff2` | the Latin and Latin Extended files Google Fonts serves, unchanged | SIL Open Font License 1.1, [OFL-Archivo.txt](OFL-Archivo.txt) |
| IBM Plex Sans and IBM Plex Mono | `IBMPlex*.woff2` | IBM's own split files, unchanged: `fonts/split/woff2` in the npm packages `@ibm/plex-sans` 2.0.0 and `@ibm/plex-mono` 2.5.0 | SIL Open Font License 1.1 with the Reserved Font Name "Plex", [OFL-IBM-Plex.txt](OFL-IBM-Plex.txt) |

Plex is used only from IBM's files, because the licence reserves its name for unmodified versions.
The `@font-face` rules at the top of the style sheet in `web/index.html` are IBM's own rules from
`css/ibm-plex-*-all.css` for the Latin1 to Latin3 subsets, pointing at `/fonts/`.
