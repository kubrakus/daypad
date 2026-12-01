import React from 'react';
import { createRoot, Root } from 'react-dom/client';
import Folders from './islands/Folders';

// Ada kaydi: app.html bir bolumu React'le cizmek istediginde DaypadIslands.mount(ad, kutu, props) cagirir.
// Paket yuklenmediyse app.html eski koduna duser; ikisi de ayni gorunumu uretir.
const ISLANDS: Record<string, (props: Record<string, unknown>) => JSX.Element> = {
  folders: (p) => <Folders {...(p as { onRootChanged?: () => void })} />,
};
const roots = new WeakMap<HTMLElement, Root>();

window.DaypadIslands = {
  version: '0.1.0',
  mount(name, el, props = {}) {
    const C = ISLANDS[name];
    if (!C) throw new Error('bilinmeyen bolum: ' + name);
    roots.get(el)?.unmount();
    const r = createRoot(el);
    roots.set(el, r);
    r.render(C(props));
    return () => { r.unmount(); roots.delete(el); };
  },
};
