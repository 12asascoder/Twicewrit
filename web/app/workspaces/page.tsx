"use client";
import { useEffect, useState } from "react";
import { Workspaces } from "@/components/Workspaces";

export default function Page() {
  const [choose, setChoose] = useState<boolean | null>(null);
  useEffect(() => setChoose(new URLSearchParams(location.search).has("choose")), []);
  return choose === null ? null : <Workspaces choose={choose} />;
}
