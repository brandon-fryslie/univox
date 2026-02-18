// Quiz types for dynamic quiz system

export interface QuizOption {
  id: string;
  text: string;
}

export interface QuizQuestion {
  id: string;
  question: string;
  type: "multiple_choice" | "single_choice";
  options: QuizOption[];
}

export interface Quiz {
  id: string;
  name: string;
  content: string;
  questions: QuizQuestion[];
}

export interface QuizState {
  currentQuiz: Quiz | null;
  currentQuestionIndex: number;
  answers: Record<string, string>; // questionId -> optionId
  isFinished: boolean;
}
