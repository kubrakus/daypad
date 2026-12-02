(function(React2, client) {
  "use strict";
  function host() {
    if (!window.DP) throw new Error("Daypad koprusu (window.DP) yok");
    return window.DP;
  }
  const api = {
    folders: () => host().api("/api/folders"),
    saveFolders: (p) => host().api("/api/folders", p),
    pickFolder: (title) => host().api("/api/pickfolder", { title })
  };
  const SRC_LBL = { Desktop: "Masaüstü", Downloads: "İndirilenler", Documents: "Belgeler" };
  function Check(props) {
    return /* @__PURE__ */ React2.createElement("label", { className: "hv", style: { alignItems: "center" } }, /* @__PURE__ */ React2.createElement("input", { type: "checkbox", checked: props.on, disabled: props.disabled, onChange: (e) => {
      var _a;
      return (_a = props.onChange) == null ? void 0 : _a.call(props, e.target.checked);
    } }), /* @__PURE__ */ React2.createElement("div", { style: { flex: 1, minWidth: 0 } }, /* @__PURE__ */ React2.createElement("b", null, props.title), " ", /* @__PURE__ */ React2.createElement("small", { "data-noi18n": true }, props.sub)));
  }
  function Folders(props) {
    const [F, setF] = React2.useState(null);
    const [kw, setKw] = React2.useState("");
    const h = host();
    React2.useEffect(() => {
      api.folders().then(setF).catch((e) => h.toast(String(e.message || e)));
    }, []);
    if (!F) return /* @__PURE__ */ React2.createElement("div", { className: "hint" }, "yükleniyor…");
    const save = async (p) => {
      try {
        const nf = await api.saveFolders(p);
        await h.refreshSettings();
        setF(nf);
        return nf;
      } catch (e) {
        h.toast(e.message);
        api.folders().then(setF).catch(() => {
        });
      }
    };
    const pick = async (title) => {
      h.toast("Klasör seçme penceresi açılıyor…");
      const r = await api.pickFolder(title).catch((e) => ({ path: null, error: e.message }));
      if (r.error) h.toast(r.error);
      return r.path;
    };
    const known = new Set(F.source_choices.map((c) => c.path));
    const drv = new Set(F.drives.map((d) => d.path));
    const toggleSrc = (p, on) => {
      const cur = new Set(F.sources);
      on ? cur.add(p) : cur.delete(p);
      if (!cur.size) return h.toast("En az bir klasör seçili kalmalı");
      setF({ ...F, sources: [...cur] });
      save({ sources: [...cur] });
    };
    const toggleEx = (p, on) => {
      const cur = new Set(F.extra_roots);
      on ? cur.add(p) : cur.delete(p);
      setF({ ...F, extra_roots: [...cur] });
      save({ extra_roots: [...cur] });
    };
    return /* @__PURE__ */ React2.createElement(React2.Fragment, null, /* @__PURE__ */ React2.createElement("div", { className: "fld" }, /* @__PURE__ */ React2.createElement("span", null, "Daypad klasörü — düzenlenen dosyalar, notlar ve kasa burada durur"), /* @__PURE__ */ React2.createElement("div", { style: { display: "flex", gap: 8, alignItems: "center" } }, /* @__PURE__ */ React2.createElement("code", { "data-noi18n": true, style: { flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } }, F.root), !F.root_lock && /* @__PURE__ */ React2.createElement("button", { className: "btn sm", onClick: async () => {
      var _a;
      const p = await pick("Daypad klasörü için bir yer seç");
      if (!p) return;
      const nf = await save({ root: p });
      if (nf) {
        h.toast("Daypad klasörü: " + h.tilde(nf.root));
        (_a = props.onRootChanged) == null ? void 0 : _a.call(props);
      }
    } }, "Değiştir…")), F.win && !F.root_lock && F.drives.length > 1 && /* @__PURE__ */ React2.createElement("div", { className: "dchips" }, /* @__PURE__ */ React2.createElement("small", { className: "hint" }, "Hangi diskte dursun?"), F.drives.map((d) => {
      const norm = (x) => x.replace(/\\/g, "/").toLowerCase();
      const on = norm(F.root).startsWith(norm(d.path));
      return /* @__PURE__ */ React2.createElement("button", { key: d.path, className: "btn sm" + (on ? " on" : ""), disabled: on, onClick: async () => {
        var _a;
        const nf = await save({ root: d.system ? F.root_default : d.path });
        if (nf) {
          h.toast("Daypad klasörü: " + h.tilde(nf.root));
          (_a = props.onRootChanged) == null ? void 0 : _a.call(props);
        }
      } }, d.label);
    })), /* @__PURE__ */ React2.createElement("small", { className: "hint" }, F.root_lock ? "Kasa bu klasörde olduğu için yeri değiştirilemez." : F.root_used ? "Değiştirirsen bu klasördeki dosyalar taşınmaz, yerinde kalır." : "Örneğin büyük dosyalar için başka bir disk (D:) seçebilirsin.")), /* @__PURE__ */ React2.createElement("div", { className: "fld" }, /* @__PURE__ */ React2.createElement("span", null, "Düzenle'nin bakacağı klasörler"), F.source_choices.map((c) => /* @__PURE__ */ React2.createElement(Check, { key: c.path, on: F.sources.includes(c.path), title: SRC_LBL[c.key] || c.key, sub: c.path, onChange: (on) => toggleSrc(c.path, on) })), F.sources.filter((x) => !known.has(x)).map((x) => /* @__PURE__ */ React2.createElement(Check, { key: x, on: true, title: h.pathName(x), sub: x, onChange: (on) => toggleSrc(x, on) })), /* @__PURE__ */ React2.createElement("button", { className: "btn sm", style: { marginTop: 4 }, onClick: async () => {
      const p = await pick("Düzenle bu klasöre de baksın");
      if (p) save({ sources: [...F.sources, p] });
    } }, "+ Klasör ekle…")), /* @__PURE__ */ React2.createElement("div", { className: "fld" }, /* @__PURE__ */ React2.createElement("span", null, "Kendi kuralların — adında bu kelime geçen dosyaları şu klasöre taşı"), (F.custom_rules || []).map((r, i) => /* @__PURE__ */ React2.createElement("div", { key: r.kw + r.dest, className: "crule" }, /* @__PURE__ */ React2.createElement("b", null, "“", r.kw, "”"), /* @__PURE__ */ React2.createElement("span", { className: "arr" }, "→"), /* @__PURE__ */ React2.createElement("code", { "data-noi18n": true, title: r.dest }, h.tilde(r.dest)), /* @__PURE__ */ React2.createElement("button", { className: "btn sm", onClick: () => {
      const rest = F.custom_rules.filter((_, j) => j !== i);
      setF({ ...F, custom_rules: rest });
      save({ custom_rules: rest });
    } }, "Kaldır"))), /* @__PURE__ */ React2.createElement("div", { className: "crule add" }, /* @__PURE__ */ React2.createElement("input", { value: kw, maxLength: 60, placeholder: "ör. fatura", onChange: (e) => setKw(e.target.value) }), /* @__PURE__ */ React2.createElement("button", { className: "btn sm", disabled: kw.trim().length < 2, onClick: async () => {
      const k = kw.trim();
      const p = await pick(`“${k}” geçen dosyalar hangi klasöre gitsin?`);
      if (!p) return;
      const nf = await save({ custom_rules: [...F.custom_rules || [], { kw: k, dest: p }] });
      if (nf) {
        setKw("");
        h.toast(`Kural eklendi: “${k}” → ${h.tilde(p)}`);
      }
    } }, "Klasör seç ve ekle…")), /* @__PURE__ */ React2.createElement("small", { className: "hint", style: { display: "block", marginTop: 4 } }, "Düzenle önce senin kurallarına bakar. Büyük/küçük harf ve Türkçe karakter fark etmez. Taşımadan önce her zaman önizleme gösterilir; hiçbir şey silinmez.")), /* @__PURE__ */ React2.createElement("div", { className: "fld" }, /* @__PURE__ */ React2.createElement("span", null, "Arama ve gezinme için erişebileceği yerler"), /* @__PURE__ */ React2.createElement(Check, { on: true, disabled: true, title: "Ev klasörün", sub: F.home }), F.drives.map((d) => /* @__PURE__ */ React2.createElement(
      Check,
      {
        key: d.path,
        on: F.extra_roots.includes(d.path),
        sub: d.path,
        title: /* @__PURE__ */ React2.createElement(React2.Fragment, null, d.label, d.system && /* @__PURE__ */ React2.createElement("small", null, " · sistem diski")),
        onChange: (on) => toggleEx(d.path, on)
      }
    )), F.extra_roots.filter((x) => !drv.has(x)).map((x) => /* @__PURE__ */ React2.createElement(Check, { key: x, on: true, title: h.pathName(x), sub: x, onChange: (on) => toggleEx(x, on) })), /* @__PURE__ */ React2.createElement("button", { className: "btn sm", style: { marginTop: 4 }, onClick: async () => {
      const p = await pick("Daypad bu klasörde de arasın");
      if (p) save({ extra_roots: [...F.extra_roots, p] });
    } }, "+ Klasör ekle…"), /* @__PURE__ */ React2.createElement("small", { className: "hint", style: { display: "block", marginTop: 4 } }, "Seçmediğin disklere Daypad hiç bakmaz. Bir diskin tamamını seçsen de sistem klasörleri (Windows, Program Files, AppData…) taranmaz.")));
  }
  const ISLANDS = {
    folders: (p) => /* @__PURE__ */ React2.createElement(Folders, { ...p })
  };
  const roots = /* @__PURE__ */ new WeakMap();
  window.DaypadIslands = {
    version: "0.1.0",
    mount(name, el, props = {}) {
      var _a;
      const C = ISLANDS[name];
      if (!C) throw new Error("bilinmeyen bolum: " + name);
      (_a = roots.get(el)) == null ? void 0 : _a.unmount();
      const r = client.createRoot(el);
      roots.set(el, r);
      r.render(C(props));
      return () => {
        r.unmount();
        roots.delete(el);
      };
    }
  };
})(React, ReactDOM);
