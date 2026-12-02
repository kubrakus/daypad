import { host } from './host';

// Sunucunun dondurdugu veri tipleri (server.py ile ayni alanlar)
export interface Drive { path: string; label: string; system?: boolean }
export interface FoldersInfo {
  root: string;
  root_default: string;
  root_lock: '' | 'vault';
  root_used: boolean;
  sources: string[];
  source_choices: { key: 'Desktop' | 'Downloads' | 'Documents' | string; path: string }[];
  extra_roots: string[];
  drives: Drive[];
  home: string;
  win?: boolean;
  custom_rules: CustomRule[];
}
/** Kullanicinin kendi tasima kurali: adinda kw gecen dosyalar dest klasorune */
export interface CustomRule { kw: string; dest: string }
export interface FoldersPatch { root?: string; sources?: string[]; extra_roots?: string[]; custom_rules?: CustomRule[] }

export const api = {
  folders: () => host().api<FoldersInfo>('/api/folders'),
  saveFolders: (p: FoldersPatch) => host().api<FoldersInfo>('/api/folders', p),
  pickFolder: (title: string) => host().api<{ path: string | null; error?: string }>('/api/pickfolder', { title }),
};
