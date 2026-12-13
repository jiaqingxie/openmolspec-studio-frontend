# MindSpec · 书生·析微

[Homepage](https://jiaqingxie.github.io/MindSpec.github.io/) · [Workspace](https://jiaqingxie.github.io/MindSpec.github.io/app/) · [中文文档](https://jiaqingxie.github.io/MindSpec.github.io/docs/zh/index.html)

The portal uses `portal.html` for the landing page and `studio-shell.js` for bilingual interface copy. The workspace is a separate static Next.js export. Model requests use the Python service configured in `assets/service-config.json`.

Build the workspace from the web repository with `NEXT_STATIC_EXPORT=1` and `NEXT_PUBLIC_BASE_PATH=/MindSpec.github.io/app`. From the studio repository, build a fresh release directory with the current bilingual manual and workspace.

```bash
python scripts/build_readthedocs.py --strict --output .runtime/manual
python scripts/build_project_site.py --output .runtime/pages --manual .runtime/manual --app ../mindspec-web/web/out
```

Publish the contents of the fresh directory as a complete snapshot so that retired pages and old JavaScript bundles are removed.
