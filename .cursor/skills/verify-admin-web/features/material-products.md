# Material products

产品管理 lists material products, filters them, and opens a create dialog. Users reach product detail from the list.

## Sub-features

- `products-list` loads `/supply/materials/products` with the toolbar and table.
- `products-search` filters by the search placeholder `搜索产品名称或产品编号`.
- `products-create-open` opens the `新建产品` dialog.
- `products-detail` opens a row’s detail when at least one product exists.

## How to get to it (user POV)

- Sidebar: 物料中心 → `产品管理`.
- Direct URL: `http://127.0.0.1:5173/supply/materials/products`.

## Driving it with cursor-ide-browser

Preconditions:

- Logged in as seed admin with `material:write`.
- Doctor green.

- **Open list.** Navigate to `/supply/materials/products` or click nav `产品管理`. Page shows button `新建产品` and search placeholder `搜索产品名称或产品编号`.
- **Search.** If any product name is known from the table, type a distinctive substring into the search box and confirm the table narrows (or shows empty). Clear search afterward.
- **Open create.** Click `新建产品`. Dialog title `新建产品` appears with category / name fields.
- **Cancel create.** Close the dialog without saving so no fixture is left behind unless you intentionally create one.
- **Optional create proof.** Only when proving write: create a uniquely named product `VERIFY-<RUN_ID>`, save, confirm the row appears, then delete it via the list delete flow. Keep artifacts; remove the fixture.
- **Proof.** `artifacts/<RUN_ID>/material-products/` with list snapshot showing toolbar + table (or empty state), and dialog snapshot if create-open was exercised.

## Gotchas

- Create requires a valid category tree; if no categories exist, the journey fails—record that in Gotchas/NOTES rather than weakening the recipe.
- Import and batch-category flows are separate; do not claim them verified from list-only proof.
- Product images and price fields may depend on MinIO; list/search/create-open do not require object storage for proof.
