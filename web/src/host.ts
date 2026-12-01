// Eski arayuzle (ui/app.html) kopru: React bolumleri ayni yardimcilari ve ayni CSS siniflarini kullanir,
// boylece gorunum birebir ayni kalir. app.html bunlari window.DP olarak verir.
export interface DPHost {
  api<T = unknown>(path: string, body?: unknown): Promise<T>;
  toast(msg: string): void;
  tilde(p: string): string;
  pathName(p: string): string;
  reloadPage(): void;
  refreshSettings(): Promise<void>;
}

declare global {
  interface Window {
    DP?: DPHost;
    DaypadIslands?: { version: string; mount(name: string, el: HTMLElement, props?: Record<string, unknown>): () => void };
  }
}

export function host(): DPHost {
  if (!window.DP) throw new Error('Daypad koprusu (window.DP) yok');
  return window.DP;
}
