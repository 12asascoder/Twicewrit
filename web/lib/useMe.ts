"use client";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { api, ApiError, Me } from "./api";

/** Client-side route guard. The API enforces access; this only decides what to show. */
export function useMe() {
  const router = useRouter();
  const query = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/me") });
  useEffect(() => {
    if (query.error instanceof ApiError && query.error.status === 401) {
      sessionStorage.setItem("tw-next", location.pathname);
      router.replace("/login");
    }
  }, [query.error, router]);
  return query;
}
