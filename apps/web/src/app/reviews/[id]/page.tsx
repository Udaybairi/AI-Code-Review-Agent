import { LiveReview } from "./LiveReview";

export default async function ReviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <LiveReview id={id} />;
}
