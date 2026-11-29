# Fonts

Served from this site so that pages load nothing from other origins. The files are the Latin and
Latin Extended subsets that Google Fonts serves, unchanged.

| Family | Files | Licence |
| --- | --- | --- |
| Archivo (display) | `Archivo-*.woff2` | SIL Open Font License 1.1, [OFL-Archivo.txt](OFL-Archivo.txt) |
| IBM Plex Sans and IBM Plex Mono | `IBMPlex*.woff2` | SIL Open Font License 1.1, [OFL-IBM-Plex.txt](OFL-IBM-Plex.txt) |

The `@font-face` rules at the top of the style sheet in `web/index.html` name each file and
its unicode range. To update: fetch the Google Fonts CSS with a current browser user agent, keep the
`latin` and `latin-ext` blocks, download their files here and point the rules at `/fonts/`.
