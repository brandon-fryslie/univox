"use client";

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import {
  ArrowLeft,
  CheckCircle2,
  Circle,
  Trophy,
  Clock,
  ChevronRight,
  RotateCcw
} from "lucide-react";
import { Quiz, QuizQuestion } from "@/types/quiz";
import LabPartner from "@/components/LabPartner";

interface QuizClientProps {
  quiz: Quiz;
}

export default function QuizClient({ quiz }: QuizClientProps) {
  const params = useParams();
  const router = useRouter();
  const [currentQuestionIndex, setCurrentQuestionIndex] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [showResults, setShowResults] = useState(false);

  const currentQuestion = quiz.questions[currentQuestionIndex];
  const progress = ((currentQuestionIndex + 1) / quiz.questions.length) * 100;
  const isLastQuestion = currentQuestionIndex === quiz.questions.length - 1;

  const handleOptionSelect = (optionId: string) => {
    setAnswers((prev) => ({
      ...prev,
      [currentQuestion.id]: optionId,
    }));
  };

  const handleNext = () => {
    if (!isLastQuestion) {
      setCurrentQuestionIndex((prev) => prev + 1);
    } else {
      setShowResults(true);
    }
  };

  const handlePrevious = () => {
    if (currentQuestionIndex > 0) {
      setCurrentQuestionIndex((prev) => prev - 1);
    }
  };

  const handleRestart = () => {
    setCurrentQuestionIndex(0);
    setAnswers({});
    setShowResults(false);
  };

  const handleFinish = () => {
    router.push("/appointment");
  };

  const selectedOption = answers[currentQuestion?.id];

  if (showResults) {
    return (
      <div style={{ animation: "fadeIn 0.5s ease-out" }}>
        {/* Results Header */}
        <div
          style={{
            background: "linear-gradient(135deg, #FF7A00 0%, #FFD15C 100%)",
            borderRadius: "32px",
            border: "6px solid #000",
            boxShadow: "12px 12px 0px #000",
            padding: "32px",
            marginBottom: "24px",
            textAlign: "center",
          }}
        >
          <div style={{ fontSize: "64px", marginBottom: "16px" }}>🎉</div>
          <h1
            style={{
              fontFamily: "'Fredoka', sans-serif",
              fontSize: "28px",
              fontWeight: 700,
              color: "#000",
              marginBottom: "8px",
            }}
          >
            Quiz Complete!
          </h1>
          <p
            style={{
              fontFamily: "'Nunito', sans-serif",
              fontSize: "16px",
              color: "#000",
              opacity: 0.8,
            }}
          >
            Great job completing {quiz.name}!
          </p>
        </div>

        {/* Summary Stats */}
        <div
          style={{
            background: "#fff",
            borderRadius: "24px",
            border: "4px solid #000",
            boxShadow: "8px 8px 0px #000",
            padding: "24px",
            marginBottom: "24px",
          }}
        >
          <div style={{ textAlign: "center", marginBottom: "24px" }}>
            <Trophy size={48} color="#FF7A00" />
          </div>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(3, 1fr)",
              gap: "16px",
              textAlign: "center",
            }}
          >
            <div
              style={{
                background: "#F4F0E6",
                borderRadius: "16px",
                padding: "16px",
                border: "3px solid #000",
              }}
            >
              <div
                style={{
                  fontFamily: "'Fredoka', sans-serif",
                  fontSize: "32px",
                  fontWeight: 700,
                  color: "#000",
                }}
              >
                {Object.keys(answers).length}
              </div>
              <div
                style={{
                  fontFamily: "'Nunito', sans-serif",
                  fontSize: "12px",
                  color: "#666",
                }}
              >
                Answered
              </div>
            </div>
            <div
              style={{
                background: "#C8E66A",
                borderRadius: "16px",
                padding: "16px",
                border: "3px solid #000",
              }}
            >
              <div
                style={{
                  fontFamily: "'Fredoka', sans-serif",
                  fontSize: "32px",
                  fontWeight: 700,
                  color: "#000",
                }}
              >
                {quiz.questions.length}
              </div>
              <div
                style={{
                  fontFamily: "'Nunito', sans-serif",
                  fontSize: "12px",
                  color: "#000",
                }}
              >
                Questions
              </div>
            </div>
            <div
              style={{
                background: "#F4F0E6",
                borderRadius: "16px",
                padding: "16px",
                border: "3px solid #000",
              }}
            >
              <div
                style={{
                  fontFamily: "'Fredoka', sans-serif",
                  fontSize: "32px",
                  fontWeight: 700,
                  color: "#000",
                }}
              >
                {Math.round(
                  (Object.keys(answers).length / quiz.questions.length) * 100
                )}
                %
              </div>
              <div
                style={{
                  fontFamily: "'Nunito', sans-serif",
                  fontSize: "12px",
                  color: "#666",
                }}
              >
                Completion
              </div>
            </div>
          </div>
        </div>

        {/* Action Buttons */}
        <div style={{ display: "flex", gap: "16px", marginBottom: "80px" }}>
          <button
            onClick={handleRestart}
            style={{
              flex: 1,
              background: "#fff",
              color: "#000",
              fontFamily: "'Fredoka', sans-serif",
              fontSize: "18px",
              fontWeight: 600,
              padding: "20px",
              borderRadius: "20px",
              border: "4px solid #000",
              boxShadow: "6px 6px 0px #000",
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: "8px",
              minHeight: "60px",
            }}
          >
            <RotateCcw size={20} />
            Retake Quiz
          </button>
          <button
            onClick={handleFinish}
            style={{
              flex: 2,
              background: "linear-gradient(135deg, #FF7A00 0%, #FFD15C 100%)",
              color: "#000",
              fontFamily: "'Fredoka', sans-serif",
              fontSize: "18px",
              fontWeight: 700,
              padding: "20px",
              borderRadius: "20px",
              border: "4px solid #000",
              boxShadow: "6px 6px 0px #000",
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: "8px",
              minHeight: "60px",
            }}
          >
            Book Session
            <ChevronRight size={24} />
          </button>
        </div>

        {/* Back Link */}
        <Link
          href="/"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: "8px",
            color: "#666",
            fontFamily: "'Nunito', sans-serif",
            fontSize: "14px",
            textDecoration: "none",
            marginBottom: "40px",
          }}
        >
          <ArrowLeft size={16} />
          Back to Quizzes
        </Link>
      </div>
    );
  }

  return (
    <div>
      {/* Quiz Header */}
      <div
        style={{
          background: "#fff",
          borderRadius: "24px",
          border: "4px solid #000",
          boxShadow: "8px 8px 0px #000",
          padding: "24px",
          marginBottom: "24px",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "12px",
            marginBottom: "16px",
          }}
        >
          <Link
            href="/"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              width: "40px",
              height: "40px",
              background: "#F4F0E6",
              borderRadius: "12px",
              border: "3px solid #000",
              color: "#000",
            }}
          >
            <ArrowLeft size={20} />
          </Link>
          <div>
            <h1
              style={{
                fontFamily: "'Fredoka', sans-serif",
                fontSize: "24px",
                fontWeight: 700,
                color: "#000",
                margin: 0,
              }}
            >
              {quiz.name}
            </h1>
            <p
              style={{
                fontFamily: "'Nunito', sans-serif",
                fontSize: "14px",
                color: "#666",
                margin: 0,
              }}
            >
              Question {currentQuestionIndex + 1} of {quiz.questions.length}
            </p>
          </div>
        </div>

        {/* Progress Bar */}
        <div
          style={{
            height: "12px",
            background: "#F4F0E6",
            borderRadius: "10px",
            border: "3px solid #000",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              height: "100%",
              width: `${progress}%`,
              background: "linear-gradient(90deg, #FF7A00 0%, #FFD15C 100%)",
              borderRadius: "6px",
              transition: "width 0.3s ease",
            }}
          />
        </div>
      </div>

      {/* Question Card */}
      <div
        style={{
          background: "#fff",
          borderRadius: "24px",
          border: "4px solid #000",
          boxShadow: "8px 8px 0px #000",
          padding: "24px",
          marginBottom: "24px",
          animation: "fadeIn 0.3s ease-out",
        }}
      >
        {/* Question */}
        <div
          style={{
            background: "#F4F0E6",
            borderRadius: "16px",
            border: "3px solid #000",
            padding: "20px",
            marginBottom: "24px",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "8px",
              marginBottom: "8px",
            }}
          >
            <div
              style={{
                background: "#C8E66A",
                borderRadius: "8px",
                padding: "4px 12px",
                border: "2px solid #000",
                fontFamily: "'Fredoka', sans-serif",
                fontSize: "12px",
                fontWeight: 700,
                color: "#000",
              }}
            >
              Q{currentQuestionIndex + 1}
            </div>
            {currentQuestion.type === "multiple_choice" && (
              <div
                style={{
                  background: "#FFD15C",
                  borderRadius: "8px",
                  padding: "4px 12px",
                  border: "2px solid #000",
                  fontFamily: "'Nunito', sans-serif",
                  fontSize: "12px",
                  fontWeight: 700,
                  color: "#000",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: "4px",
                  }}
                >
                  <CheckCircle2 size={12} />
                  Multiple Choice
                </div>
              </div>
            )}
          </div>
          <h2
            style={{
              fontFamily: "'Fredoka', sans-serif",
              fontSize: "22px",
              fontWeight: 700,
              color: "#000",
              margin: 0,
              lineHeight: 1.4,
            }}
          >
            {currentQuestion.question}
          </h2>
        </div>

        {/* Options */}
        <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          {currentQuestion.options?.map((option, index) => {
            const isSelected = selectedOption === option.id;
            const colors = [
              { bg: "#C8E66A", border: "#000" },
              { bg: "#FFD15C", border: "#000" },
              { bg: "#FFB5A7", border: "#000" },
              { bg: "#A7C7E7", border: "#000" },
              { bg: "#D8BFD8", border: "#000" },
            ];
            const color = colors[index % colors.length];

            return (
              <button
                key={option.id}
                onClick={() => handleOptionSelect(option.id)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "16px",
                  background: isSelected ? color.bg : "#fff",
                  borderRadius: "16px",
                  border: isSelected ? `4px solid ${color.border}` : "3px solid #ddd",
                  boxShadow: isSelected ? "4px 4px 0px #000" : "none",
                  padding: "16px 20px",
                  cursor: "pointer",
                  textAlign: "left",
                  width: "100%",
                  transition: "all 0.2s ease",
                }}
              >
                <div
                  style={{
                    width: "28px",
                    height: "28px",
                    borderRadius: "50%",
                    border: `3px solid ${isSelected ? "#000" : "#ccc"}`,
                    background: isSelected ? "#000" : "#fff",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    flexShrink: 0,
                  }}
                >
                  {isSelected && <CheckCircle2 size={16} color="#fff" />}
                  {!isSelected && (
                    <Circle size={16} color="transparent" />
                  )}
                </div>
                <div
                  style={{
                    fontFamily: "'Nunito', sans-serif",
                    fontSize: "16px",
                    fontWeight: isSelected ? 700 : 600,
                    color: "#000",
                    flex: 1,
                  }}
                >
                  {option.text}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Navigation */}
      <div
        style={{
          display: "flex",
          gap: "16px",
          marginBottom: "80px",
        }}
      >
        <button
          onClick={handlePrevious}
          disabled={currentQuestionIndex === 0}
          style={{
            flex: 1,
            background: currentQuestionIndex === 0 ? "#f0f0f0" : "#F4F0E6",
            color: currentQuestionIndex === 0 ? "#ccc" : "#000",
            fontFamily: "'Fredoka', sans-serif",
            fontSize: "16px",
            fontWeight: 600,
            padding: "16px",
            borderRadius: "16px",
            border: "4px solid #000",
            boxShadow: currentQuestionIndex === 0 ? "none" : "4px 4px 0px #000",
            cursor: currentQuestionIndex === 0 ? "not-allowed" : "pointer",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: "8px",
            opacity: currentQuestionIndex === 0 ? 0.5 : 1,
          }}
        >
          <ArrowLeft size={20} />
          Previous
        </button>
        <button
          onClick={handleNext}
          disabled={!selectedOption}
          style={{
            flex: 2,
            background: selectedOption
              ? "linear-gradient(135deg, #FF7A00 0%, #FFD15C 100%)"
              : "#f0f0f0",
            color: selectedOption ? "#000" : "#ccc",
            fontFamily: "'Fredoka', sans-serif",
            fontSize: "16px",
            fontWeight: 700,
            padding: "16px",
            borderRadius: "16px",
            border: "4px solid #000",
            boxShadow: selectedOption ? "4px 4px 0px #000" : "none",
            cursor: selectedOption ? "pointer" : "not-allowed",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: "8px",
            opacity: selectedOption ? 1 : 0.5,
          }}
        >
          {isLastQuestion ? (
            <>
              Finish
              <CheckCircle2 size={20} />
            </>
          ) : (
            <>
              Next Question
              <ChevronRight size={20} />
            </>
          )}
        </button>
      </div>

      {/* Lab Partner AI Companion - Integrated with Quiz Context */}
      <LabPartner
        currentQuestionId={currentQuestion?.id}
        currentQuestionText={currentQuestion?.question}
      />
    </div>
  );
}
