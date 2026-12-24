import { create } from "zustand";

type Ui = { sidebar: boolean; palette: boolean; newTicket: boolean; set: (v: Partial<Omit<Ui, "set">>) => void };
export const useUi = create<Ui>((set) => ({ sidebar: false, palette: false, newTicket: false, set }));
