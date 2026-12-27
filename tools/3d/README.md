# 3D-Bibliothek neu bauen

`app/static/pillen-vendor.min.js` enthält nur die Teile von three.js und cannon-es,
die `app/static/pillen.js` braucht. Fehlt dort etwas, in `entry.js` ergänzen und neu bauen:

```bash
mkdir /tmp/bau && cp entry.js /tmp/bau && cd /tmp/bau
npm init -y && npm i three@0.187 cannon-es@0.20.0 esbuild
npx esbuild entry.js --bundle --format=esm --minify --legal-comments=inline --outfile=pillen-vendor.min.js
```

Danach die Datei nach `app/static/` kopieren. Auf dem Server selbst ist kein Node nötig.
