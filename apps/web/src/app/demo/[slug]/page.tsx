import { notFound } from "next/navigation";

import { ReviewView } from "@/components/ReviewView";

import { demoBundle, demoIndex } from "../data";

export async function generateStaticParams() {
  return (await demoIndex()).map((d) => ({ slug: d.demo_slug ?? "" })).filter((p) => p.slug);
}

export default async function DemoReview({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const bundle = await demoBundle(slug);
  if (!bundle) notFound();
  return (
    <div className="stack">
      <div className="banner info small">Demo review: {bundle.description}. Read-only, pre-computed.</div>
      <ReviewView bundle={bundle} />
    </div>
  );
}
