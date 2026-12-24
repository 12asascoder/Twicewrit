"use client";
import { useParams } from "next/navigation";
import { Join } from "@/components/Join";

export default function Page() {
  return <Join initial={String(useParams().token)} />;
}
