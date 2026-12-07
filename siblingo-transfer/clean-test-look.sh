cd /app/backend
python - <<'PY'
import asyncio
from db import db
async def main():
 r=await db.contributor_looks.delete_many({"name":"Accepted terms payout test"})
 print("deleted",r.deleted_count)
asyncio.run(main())
PY
