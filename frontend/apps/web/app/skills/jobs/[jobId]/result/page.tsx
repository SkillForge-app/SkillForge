import { Suspense } from "react";
import Translated from "@/components/translated";
import { LoaderCircle } from "lucide-react";
import SkillResultView from "./result-view";

type ResultPageProps = {
  params: Promise<{ jobId: string }>;
};

export default function ResultPage(props: ResultPageProps) {
  return (
    <Suspense fallback={<ResultPageFallback />}>
      <ResolvedResultPage {...props} />
    </Suspense>
  );
}

async function ResolvedResultPage({ params }: ResultPageProps) {
  const { jobId } = await params;
  return <SkillResultView jobId={jobId} />;
}

function ResultPageFallback() {
  return (
    <main className="skill-result-page">
      <div className="skill-result-main" role="status" aria-live="polite">
        <span className="skill-result-status-icon skill-result-status-pending">
          <LoaderCircle size={23} aria-hidden="true" />
        </span>
        <p className="skill-result-description">
          <Translated k="result.loadingFallback" />
        </p>
      </div>
    </main>
  );
}
