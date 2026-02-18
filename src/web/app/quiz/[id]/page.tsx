import { notFound } from "next/navigation";
import { defaultQuizzes } from "@/lib/quiz-data";
import QuizClient from "./QuizClient";

// Generate static params for all quizzes at build time
export function generateStaticParams() {
  return defaultQuizzes.map((quiz) => ({
    id: quiz.id,
  }));
}

interface QuizPageProps {
  params: {
    id: string;
  };
}

export default function QuizPage({ params }: QuizPageProps) {
  const quiz = defaultQuizzes.find((q) => q.id === params.id);

  if (!quiz) {
    notFound();
  }

  return <QuizClient quiz={quiz} />;
}
