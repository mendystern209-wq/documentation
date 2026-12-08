import React from "react";

// Product-only head-to-toe arrangement: one continuous composition, with each piece
// floating where it is worn. No figure, silhouette, person imagery, or inner item cards.
const SLOTS = [
  { id: "head", label: "Head & hair", short: "Head", top: 0, labelTop: 24, width: 76, height: 76, z: 50, spread: 44 },
  { id: "top", label: "Top · dress · outerwear", short: "Top", top: 64, labelTop: 124, width: 168, height: 168, z: 30, spread: 56 },
  { id: "bottom", label: "Bottoms", short: "Bottom", top: 176, labelTop: 226, width: 136, height: 136, z: 20, spread: 48 },
  { id: "legs", label: "Socks & tights", short: "Socks", top: 304, labelTop: 316, width: 96, height: 56, z: 40, spread: 42 },
  { id: "feet", label: "Shoes", short: "Shoes", top: 350, labelTop: 368, width: 104, height: 60, z: 35, spread: 44 },
];

export function outfitLayer(item) {
  const c = `${item.category || ""} ${item.name || ""}`.toLowerCase();
  if (/shoe|boot|sneaker|sandal|slipper|footwear|loafer|mary jane/.test(c)) return "feet";
  if (/sock|tight/.test(c) && !/dress|set/.test(item.category || "")) return "legs";
  if (/hat|beanie|headband|bow|hair|clip|barrette|kippah|yarmulke|cap\b|turban|scrunchie/.test(c)) return "head";
  if (/skirt|pant|trouser|short|legging|jean|bottom/.test(c)) return "bottom";
  if (/outerwear|jacket|coat|cardigan|vest|blazer|sweater|hoodie|sweatshirt|pullover|robe|parka|puffer/.test(c)) return "outer";
  if (/dress|top|shirt|blouse|jumper|one piece|set|overall|romper|pajama|sleep|at home|clothing|tunic|polo/.test(c)) return "top";
  return "other";
}

const dollars = (n) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(Number(n));

const cutoutCache = new Map();

function lightNeutral(data, o) {
  const r = data[o], g = data[o + 1], b = data[o + 2];
  const hi = Math.max(r, g, b), lo = Math.min(r, g, b);
  return r > 222 && g > 222 && b > 222 && hi - lo < 22;
}

function makeCutout(img) {
  const scale = Math.min(1, 700 / Math.max(img.naturalWidth || img.width, img.naturalHeight || img.height));
  const w = Math.max(1, Math.round((img.naturalWidth || img.width) * scale));
  const h = Math.max(1, Math.round((img.naturalHeight || img.height) * scale));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(img, 0, 0, w, h);
  const image = ctx.getImageData(0, 0, w, h);
  const data = image.data;
  const visited = new Uint8Array(w * h);
  const stack = [];
  const push = (x, y) => {
    const p = y * w + x;
    if (!visited[p] && lightNeutral(data, p * 4)) {
      visited[p] = 1;
      stack.push(p);
    }
  };
  for (let x = 0; x < w; x += 1) { push(x, 0); push(x, h - 1); }
  for (let y = 0; y < h; y += 1) { push(0, y); push(w - 1, y); }
  while (stack.length) {
    const p = stack.pop();
    data[p * 4 + 3] = 0;
    const x = p % w, y = Math.floor(p / w);
    if (x > 0) push(x - 1, y);
    if (x < w - 1) push(x + 1, y);
    if (y > 0) push(x, y - 1);
    if (y < h - 1) push(x, y + 1);
  }
  ctx.putImageData(image, 0, 0);
  let minX = w, minY = h, maxX = -1, maxY = -1;
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      if (data[(y * w + x) * 4 + 3] > 8) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (maxX < minX || maxY < minY) return canvas.toDataURL("image/png");
  const pad = Math.ceil(Math.max(w, h) * 0.025);
  minX = Math.max(0, minX - pad);
  minY = Math.max(0, minY - pad);
  maxX = Math.min(w - 1, maxX + pad);
  maxY = Math.min(h - 1, maxY + pad);
  const cw = maxX - minX + 1, ch = maxY - minY + 1;
  const cropped = document.createElement("canvas");
  cropped.width = cw;
  cropped.height = ch;
  cropped.getContext("2d").drawImage(canvas, minX, minY, cw, ch, 0, 0, cw, ch);
  return cropped.toDataURL("image/png");
}

function useCutoutImage(src) {
  const [readySrc, setReadySrc] = React.useState(src ? cutoutCache.get(src) : null);
  React.useEffect(() => {
    let live = true;
    if (!src) { setReadySrc(null); return undefined; }
    if (cutoutCache.has(src)) { setReadySrc(cutoutCache.get(src)); return undefined; }
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => {
      try {
        const cutout = makeCutout(img);
        cutoutCache.set(src, cutout);
        if (live) setReadySrc(cutout);
      } catch {
        if (live) setReadySrc(src);
      }
    };
    img.onerror = () => { if (live) setReadySrc(src); };
    img.src = src;
    return () => { live = false; };
  }, [src]);
  return readySrc || src;
}

function ProductImage({ item, className }) {
  const src = useCutoutImage(item.image_url);
  return <img src={src} alt={item.name} className={className} draggable="false" />;
}

function FloatingPiece({ item, slot, index, count, onRemove, testPrefix = "outfit-item" }) {
  const centerOffset = count > 1 ? (index - (count - 1) / 2) * slot.spread : 0;
  const scale = count > 1 ? (index === 0 ? 0.9 : 0.72) : 1;
  const style = {
    top: `${slot.top}px`,
    left: `calc(50% + ${centerOffset}px)`,
    width: `${slot.width}px`,
    height: `${slot.height}px`,
    zIndex: slot.z + (index === 0 ? 4 : index),
    transform: `translateX(-50%) scale(${scale})`,
    transformOrigin: "center center",
  };
  return (
    <figure className="absolute m-0" style={style} data-testid={`${testPrefix}-${item.key || item.name}`} title={item.name}>
      {item.image_url ? (
        <ProductImage
          item={item}
          className="h-full w-full object-contain drop-shadow-[0_10px_14px_rgba(70,30,60,0.16)]"
        />
      ) : (
        <figcaption className="h-full w-full flex items-center justify-center text-center text-[11px] font-semibold text-ink leading-tight">
          {item.name}
        </figcaption>
      )}
      {onRemove && (
        <button
          type="button"
          onClick={() => onRemove(item)}
          aria-label={`Remove ${item.name} from listing`}
          data-testid={`outfit-remove-${item.key || item.name}`}
          className="absolute -top-2 -right-2 h-6 w-6 rounded-full bg-white/95 border border-line text-ink text-xs font-bold leading-none shadow-sm"
        >
          ×
        </button>
      )}
    </figure>
  );
}

function OtherPiece({ item, index, onRemove }) {
  const style = {
    top: `${198 + index * 58}px`,
    right: "4px",
    width: "54px",
    height: "54px",
    zIndex: 45 + index,
  };
  return (
    <figure className="absolute m-0" style={style} data-testid={`outfit-item-${item.key || item.name}`} title={item.name}>
      {item.image_url ? (
        <ProductImage item={item} className="h-full w-full object-contain drop-shadow-[0_8px_10px_rgba(70,30,60,0.14)]" />
      ) : (
        <figcaption className="h-full w-full flex items-center justify-center text-center text-[10px] font-semibold text-ink leading-tight">{item.name}</figcaption>
      )}
      {onRemove && (
        <button type="button" onClick={() => onRemove(item)} aria-label={`Remove ${item.name} from listing`} data-testid={`outfit-remove-${item.key || item.name}`} className="absolute -top-2 -right-2 h-5 w-5 rounded-full bg-white/95 border border-line text-ink text-[10px] font-bold leading-none shadow-sm">×</button>
      )}
    </figure>
  );
}

function isDressLike(item) {
  return /dress|jumper|one piece|romper|overall|set/.test(`${item.category || ""} ${item.name || ""}`.toLowerCase());
}

function outfitPiecesByLayer(items) {
  const by = {};
  items.forEach((i) => { const l = outfitLayer(i); (by[l] = by[l] || []).push(i); });
  return by;
}

export function buildOutfitSets(items = []) {
  const by = outfitPiecesByLayer(items);
  const bases = [
    ...items.filter((i) => outfitLayer(i) === "top"),
    ...items.filter((i) => outfitLayer(i) === "outer"),
  ];
  const bottoms = by.bottom || [];
  const shared = items.filter((i) => ["head", "legs", "feet", "other"].includes(outfitLayer(i)));
  if (!bases.length && !bottoms.length) return [items];
  const count = Math.max(bases.length, bottoms.length, 1);
  return Array.from({ length: count }, (_, index) => {
    const base = bases.length ? bases[Math.min(index, bases.length - 1)] : null;
    const bottom = bottoms.length ? bottoms[Math.min(index, bottoms.length - 1)] : null;
    const pieces = [];
    if (base) pieces.push(base);
    if (bottom && !(base && isDressLike(base))) pieces.push(bottom);
    pieces.push(...shared);
    return pieces;
  });
}

function OutfitDetails({ items }) {
  return (
    <ul className="mt-2 pt-3 border-t border-line/70 grid sm:grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-ink-soft" data-testid="outfit-details-list">
      {items.map((i) => (
        <li key={i.key || i.name} className="flex justify-between gap-2">
          <span className="min-w-0 truncate"><b className="text-ink">{i.name}</b>{i.size ? ` · size ${i.size}` : ""}</span>
          <span className="shrink-0">{i.price != null && i.price !== "" ? dollars(i.price) : ""}</span>
        </li>
      ))}
    </ul>
  );
}

function SingleOutfitComposition({ items = [], onRemove, compact = false, showDetails = false, setLabel = "Head-to-toe arrangement", setIndex = 0 }) {
  const by = {};
  items.forEach((i) => { const l = outfitLayer(i); (by[l] = by[l] || []).push(i); });
  const hasDress = (by.top || []).some((i) => /dress|jumper|one piece|romper|overall|set/.test(`${i.category} ${i.name}`.toLowerCase()));
  const height = compact ? 380 : 418;

  return (
    <section className="rounded-3xl border border-line bg-blush p-4" data-testid="outfit-composition" aria-label="Head-to-toe arrangement">
      <header className="flex items-baseline justify-between gap-3 mb-2">
        <h3 className="font-heading font-bold text-sm text-ink">{setLabel}</h3>
        <p className="text-[11px] text-ink-soft" data-testid="outfit-composition-note">Product-only layout — no figure.</p>
      </header>

      <div className="relative mx-auto w-full max-w-[360px]" style={{ height: `${height}px` }} data-testid="outfit-single-layout">
        {SLOTS.map((slot) => {
          const list = slot.id === "top" ? [...(by.top || []), ...(by.outer || [])] : by[slot.id] || [];
          const visible = list.slice(0, 3);
          const emptyText = slot.id === "bottom" && hasDress ? `${slot.short} — covered by the dress / set` : `${slot.short} — not added`;
          return (
            <React.Fragment key={slot.id}>
              <span className="absolute left-0 max-w-[54px] text-right text-[10px] font-semibold leading-tight text-ink-soft" style={{ top: `${slot.labelTop}px` }}>
                {slot.short}
              </span>
              {!list.length && (
                <span className="absolute right-0 text-[10px] text-ink-muted" style={{ top: `${slot.labelTop}px` }} data-testid={`outfit-empty-${slot.id}`}>
                  {emptyText}
                </span>
              )}
              <div data-testid={`outfit-slot-${slot.id}`} className="contents">
                {visible.map((item, index) => (
                  <FloatingPiece key={item.key || item.name} item={item} slot={slot} index={index} count={visible.length} onRemove={onRemove} />
                ))}
              </div>
              {list.length > 3 && (
                <span className="absolute text-[10px] font-bold text-ink-soft" style={{ top: `${slot.top + slot.height - 6}px`, left: `calc(50% + ${slot.width / 2 + 20}px)`, zIndex: slot.z + 8 }} data-testid={`outfit-extra-${slot.id}`}>
                  +{list.length - 3}
                </span>
              )}
            </React.Fragment>
          );
        })}

        {(by.other || []).length > 0 && (
          <div className="contents" data-testid="outfit-slot-other">
            <span className="absolute right-0 top-[172px] text-[10px] font-semibold text-ink-soft">Finishing</span>
            {by.other.slice(0, 3).map((item, index) => <OtherPiece key={item.key || item.name} item={item} index={index} onRemove={onRemove} />)}
            {by.other.length > 3 && <span className="absolute right-2 top-[382px] text-[10px] font-bold text-ink-soft">+{by.other.length - 3}</span>}
          </div>
        )}
      </div>

      {showDetails && <OutfitDetails items={items} />}
    </section>
  );
}

export function OutfitComposition({ items = [], onRemove, compact = false, showDetails = false }) {
  const sets = buildOutfitSets(items);
  if (sets.length <= 1) {
    return <SingleOutfitComposition items={items} onRemove={onRemove} compact={compact} showDetails={showDetails} />;
  }
  return (
    <div className="space-y-4" data-testid="outfit-separated-sets">
      {sets.map((setItems, index) => (
        <SingleOutfitComposition
          key={`set-${index}-${setItems.map((i) => i.key || i.name).join("-")}`}
          items={setItems}
          onRemove={onRemove}
          compact={compact}
          showDetails={false}
          setLabel={`Set ${index + 1} · head-to-toe`}
          setIndex={index}
        />
      ))}
      {showDetails && (
        <section className="rounded-3xl border border-line bg-white p-4" data-testid="outfit-combined-details" aria-label="All selected pieces">
          <h3 className="font-heading font-bold text-sm text-ink">All selected pieces</h3>
          <OutfitDetails items={items} />
        </section>
      )}
    </div>
  );
}

export function SelectedItemsCard({ items = [], onRemove, title = "Selected items" }) {
  return (
    <section className="rounded-3xl border border-line bg-white p-4" data-testid="selected-items-card" aria-label={title}>
      <h3 className="font-heading font-bold text-sm text-ink mb-2">{title} <span className="text-ink-soft font-normal">· {items.length}</span></h3>
      <ul className="divide-y divide-line/70" data-testid="selected-items-list">
        {items.map((i) => (
          <li key={i.key || i.name} className="flex items-center gap-3 py-2 text-sm" data-testid={`selected-item-${i.key || i.name}`}>
            {i.image_url ? <img src={i.image_url} alt="" className="h-10 w-10 rounded-xl object-contain bg-cream/60 border border-line" /> : <span className="h-10 w-10 rounded-xl bg-cream/60 border border-line inline-block" />}
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-ink truncate">{i.name}</p>
              <p className="text-xs text-ink-soft">{[i.size ? `Size ${i.size}` : i.kind === "accessory" ? "One size" : "", i.price != null && i.price !== "" ? dollars(i.price) : "", i.retailer || ""].filter(Boolean).join(" · ")}</p>
            </div>
            {onRemove && <button type="button" onClick={() => onRemove(i)} aria-label={`Remove ${i.name}${i.size ? ` size ${i.size}` : ""} from listing`} data-testid={`selected-remove-${i.key || i.name}`} className="min-h-9 px-3 rounded-full border border-line text-xs font-bold text-ink hover:bg-blush/40">Remove</button>}
          </li>
        ))}
      </ul>
    </section>
  );
}
