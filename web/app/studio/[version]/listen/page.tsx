import { Listen } from "@/components/listen";

export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ version: string }>;
  searchParams: Promise<{ chapter?: string }>;
}) {
  const [{ version }, { chapter }] = await Promise.all([params, searchParams]);
  return <Listen version={version} preview chapter={Number(chapter) || 1} />;
}
