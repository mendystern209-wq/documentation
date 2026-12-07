from pathlib import Path
p=Path('/app/frontend/src/pages/LuluCatalog.jsx')
s=p.read_text()
old='''function ProductDetailsModal({ product, onClose }) {
  const [zoomed, setZoomed] = useState(false);
  const rows = product.variants || [];
  return (
    <div className="fixed inset-0 z-[80] flex items-center justify-center bg-ink/45 p-3" role="dialog" aria-modal="true" aria-label={`${product.title} details`} data-testid={`product-details-${product.handle}`} onClick={onClose}>
'''
new='''function ProductDetailsModal({ product, onClose }) {
  const [zoomed, setZoomed] = useState(false);
  const rows = product.variants || [];
  useEffect(() => {
    const closeOnEscape = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-[120] flex items-center justify-center bg-ink/45 p-3" role="dialog" aria-modal="true" aria-label={`${product.title} details`} data-testid={`product-details-${product.handle}`} onClick={onClose}>
'''
if old not in s: raise SystemExit('product details modal block not found')
s=s.replace(old,new,1)
p.write_text(s)
print('product details modal raised above header with escape close')
