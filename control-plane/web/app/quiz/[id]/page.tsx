import { notFound } from "next/navigation";
import QuizClient from "./QuizClient";
import type { Quiz } from "@/types/quiz";

// Inline quiz data to avoid module resolution issues
const defaultQuizzes: Quiz[] = [
  {
    id: '1',
    name: 'Space Explorer',
    content: 'Journey through the cosmos and test your knowledge of planets, stars, and galaxies!',
    questions: [
      {
        id: 'q1',
        question: 'Which planet is known as the Red Planet?',
        type: 'single_choice',
        options: [
          { id: 'a', text: 'Venus' },
          { id: 'b', text: 'Mars' },
          { id: 'c', text: 'Jupiter' },
          { id: 'd', text: 'Saturn' },
        ],
      },
    ],
  },
  {
    id: '2',
    name: 'Ocean Discovery',
    content: 'Dive deep into the mysteries of the ocean and marine life!',
    questions: [
      {
        id: 'q1',
        question: 'What is the largest ocean on Earth?',
        type: 'single_choice',
        options: [
          { id: 'a', text: 'Atlantic Ocean' },
          { id: 'b', text: 'Indian Ocean' },
          { id: 'c', text: 'Arctic Ocean' },
          { id: 'd', text: 'Pacific Ocean' },
        ],
      },
    ],
  },
  {
    id: '3',
    name: 'Dinosaur World',
    content: 'Travel back in time to the age of dinosaurs!',
    questions: [
      {
        id: 'q1',
        question: 'Which dinosaur had the largest brain relative to body size?',
        type: 'single_choice',
        options: [
          { id: 'a', text: 'T-Rex' },
          { id: 'b', text: 'Stegosaurus' },
          { id: 'c', text: 'Troodon' },
          { id: 'd', text: 'Triceratops' },
        ],
      },
    ],
  },
];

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
