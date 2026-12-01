import React, { useEffect, useState } from 'react';
import { api, FoldersInfo, FoldersPatch } from '../api';
import { host } from '../host';

const SRC_LBL: Record<string, string> = { Desktop: 'Masaüstü', Downloads: 'İndirilenler', Documents: 'Belgeler' };

function Check(props: { on: boolean; title: React.ReactNode; sub: string; disabled?: boolean; onChange?: (on: boolean) => void }) {
  return (
    <label className="hv" style={{ alignItems: 'center' }}>
      <input type="checkbox" checked={props.on} disabled={props.disabled} onChange={(e) => props.onChange?.(e.target.checked)} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <b>{props.title}</b> <small data-noi18n>{props.sub}</small>
      </div>
    </label>
  );
}

/** Ayarlar › Klasorler: Daypad klasoru, Duzenle'nin baktigi klasorler, erisilecek diskler. */
export default function Folders(props: { onRootChanged?: () => void }) {
  const [F, setF] = useState<FoldersInfo | null>(null);
  const h = host();

  useEffect(() => {
    api.folders().then(setF).catch((e) => h.toast(String(e.message || e)));
  }, []);

  if (!F) return <div className="hint">yükleniyor…</div>;

  const save = async (p: FoldersPatch) => {
    try {
      const nf = await api.saveFolders(p);
      await h.refreshSettings();
      setF(nf);
      return nf;
    } catch (e) {
      h.toast((e as Error).message);
      api.folders().then(setF).catch(() => {});
    }
  };
  const pick = async (title: string) => {
    h.toast('Klasör seçme penceresi açılıyor…');
    const r = await api.pickFolder(title).catch((e) => ({ path: null, error: (e as Error).message }));
    if (r.error) h.toast(r.error);
    return r.path;
  };
  const known = new Set(F.source_choices.map((c) => c.path));
  const drv = new Set(F.drives.map((d) => d.path));
  // kutucuk hemen degisir (eski arayuzdeki gibi), sunucu yaniti gelince kesin hal yazilir
  const toggleSrc = (p: string, on: boolean) => {
    const cur = new Set(F.sources);
    on ? cur.add(p) : cur.delete(p);
    if (!cur.size) return h.toast('En az bir klasör seçili kalmalı');
    setF({ ...F, sources: [...cur] });
    save({ sources: [...cur] });
  };
  const toggleEx = (p: string, on: boolean) => {
    const cur = new Set(F.extra_roots);
    on ? cur.add(p) : cur.delete(p);
    setF({ ...F, extra_roots: [...cur] });
    save({ extra_roots: [...cur] });
  };

  return (
    <>
      <div className="fld">
        <span>Daypad klasörü — düzenlenen dosyalar, notlar ve kasa burada durur</span>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <code data-noi18n style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{F.root}</code>
          {!F.root_lock && (
            <button className="btn sm" onClick={async () => {
              const p = await pick('Daypad klasörü için bir yer seç');
              if (!p) return;
              const nf = await save({ root: p });
              if (nf) { h.toast('Daypad klasörü: ' + h.tilde(nf.root)); props.onRootChanged?.(); }
            }}>Değiştir…</button>
          )}
        </div>
        <small className="hint">
          {F.root_lock ? 'Kasa bu klasörde olduğu için yeri değiştirilemez.'
            : F.root_used ? 'Değiştirirsen bu klasördeki dosyalar taşınmaz, yerinde kalır.'
            : 'Örneğin büyük dosyalar için başka bir disk (D:) seçebilirsin.'}
        </small>
      </div>
      <div className="fld">
        <span>Düzenle'nin bakacağı klasörler</span>
        {F.source_choices.map((c) => (
          <Check key={c.path} on={F.sources.includes(c.path)} title={SRC_LBL[c.key] || c.key} sub={c.path} onChange={(on) => toggleSrc(c.path, on)} />
        ))}
        {F.sources.filter((x) => !known.has(x)).map((x) => (
          <Check key={x} on title={h.pathName(x)} sub={x} onChange={(on) => toggleSrc(x, on)} />
        ))}
        <button className="btn sm" style={{ marginTop: 4 }} onClick={async () => {
          const p = await pick('Düzenle bu klasöre de baksın');
          if (p) save({ sources: [...F.sources, p] });
        }}>+ Klasör ekle…</button>
      </div>
      <div className="fld">
        <span>Arama ve gezinme için erişebileceği yerler</span>
        <Check on disabled title="Ev klasörün" sub={F.home} />
        {F.drives.map((d) => (
          <Check key={d.path} on={F.extra_roots.includes(d.path)} sub={d.path}
            title={<>{d.label}{d.system && <small> · sistem diski</small>}</>} onChange={(on) => toggleEx(d.path, on)} />
        ))}
        {F.extra_roots.filter((x) => !drv.has(x)).map((x) => (
          <Check key={x} on title={h.pathName(x)} sub={x} onChange={(on) => toggleEx(x, on)} />
        ))}
        <button className="btn sm" style={{ marginTop: 4 }} onClick={async () => {
          const p = await pick('Daypad bu klasörde de arasın');
          if (p) save({ extra_roots: [...F.extra_roots, p] });
        }}>+ Klasör ekle…</button>
        <small className="hint" style={{ display: 'block', marginTop: 4 }}>
          Seçmediğin disklere Daypad hiç bakmaz. Bir diskin tamamını seçsen de sistem klasörleri (Windows, Program Files, AppData…) taranmaz.
        </small>
      </div>
    </>
  );
}
