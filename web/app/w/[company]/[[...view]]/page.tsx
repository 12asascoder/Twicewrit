"use client";
import { useParams } from "next/navigation";
import { Shell } from "@/components/Shell";

export default function Page() {
  const params = useParams<{ company: string; view?: string[] }>();
  return <Shell companyId={params.company} view={params.view?.[0] ?? ""} />;
}
