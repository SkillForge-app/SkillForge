import { Suspense } from "react";
import Translated from "@/components/translated";
import SkillReviewPage from "./review-page";

type ReviewRouteProps = {
  params: Promise<{ skillId: string }>;
};

export default function ReviewRoute(props: ReviewRouteProps) {
  return (
    <Suspense fallback={<ReviewFallback />}>
      <ResolvedReviewRoute {...props} />
    </Suspense>
  );
}

async function ResolvedReviewRoute({ params }: ReviewRouteProps) {
  const { skillId } = await params;
  return <SkillReviewPage skillId={skillId} />;
}

function ReviewFallback() {
  return (
    <main className="skill-review-page">
      <div className="skill-review-loading" role="status" aria-live="polite">
        <Translated k="review.loadingFallback" />
      </div>
    </main>
  );
}
