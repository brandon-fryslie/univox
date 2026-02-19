"use client";

import Link from "next/link";
import { HelpCircle, Target, Calendar } from "lucide-react";
import { ContextAwareUI } from "@/components/ContextAwareUI";

// Simple quiz data inline to avoid type conflicts
const quizzes = [
  {
    id: '1',
    name: 'Space Explorer',
    content: 'Journey through the cosmos and test your knowledge of planets, stars, and galaxies!',
    icon: '🚀',
    questions: [],
  },
  {
    id: '2',
    name: 'Ocean Discovery',
    content: 'Dive deep into the mysteries of the ocean and marine life!',
    icon: '🐋',
    questions: [],
  },
  {
    id: '3',
    name: 'Dinosaur World',
    content: 'Travel back in time to the age of dinosaurs!',
    icon: '🦕',
    questions: [],
  },
];

export default function HomePage() {

  return (
    <div className="min-h-full">
      {/* Hero Section */}
      <section className="hero-section">
        <span className="hero-emoji">🚀</span>
        <h1 className="hero-title">
          Ready for a<br />Science Adventure?
        </h1>
        <p className="hero-subtitle">
          Test your knowledge with fun science quizzes and discover 
          the wonders of our world! 🌟
        </p>
        

      </section>

      {/* Quiz Boxes Container */}
      <div className="question-card-container">
        <div className="text-center mb-6">
          <div className="inline-flex items-center gap-2 bg-blueberry-100 text-blueberry-700 px-4 py-2 rounded-full font-bold mb-4">
            <Target className="w-5 h-5" />
            <span>Choose a Quiz</span>
          </div>
          <h2 className="font-fredoka text-2xl md:text-3xl font-bold text-softgray-800">
            Pick a Quiz to Test Your Knowledge!
          </h2>
        </div>

        <p className="text-center text-softgray-600 text-lg mb-8 font-inter">
          Select one of the quizzes below and see how much you know about science!
        </p>

        {/* Quiz Boxes - Dynamic from .env */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-6 max-w-3xl mx-auto">
          {quizzes.map((quiz, index) => {
            // Alternate colors for quiz boxes
            const colorSchemes = [
              {
                bg: "from-sunshine-100 to-sunshine-200",
                border: "border-sunshine-300",
                iconBg: "bg-sunshine-400",
                icon: "🧪",
              },
              {
                bg: "from-lime-100 to-lime-200",
                border: "border-lime-300",
                iconBg: "bg-lime-400",
                icon: "🚀",
              },
              {
                bg: "from-tangerine-100 to-tangerine-200",
                border: "border-tangerine-300",
                iconBg: "bg-tangerine-400",
                icon: "🔬",
              },
              {
                bg: "from-blueberry-100 to-blueberry-200",
                border: "border-blueberry-300",
                iconBg: "bg-blueberry-400",
                icon: "🌟",
              },
            ];
            const scheme = colorSchemes[index % colorSchemes.length];

            return (
              <Link
                key={quiz.id}
                href={`/quiz/${quiz.id}`}
                className={`flex flex-col items-center text-center p-6 bg-gradient-to-r ${scheme.bg}
                           rounded-3xl border-4 ${scheme.border} shadow-chunky
                           hover:shadow-chunky-lg hover:-translate-y-2 transition-all active:scale-[0.98]`}
              >
                <div className={`w-20 h-20 ${scheme.iconBg} rounded-2xl flex items-center justify-center text-4xl mb-4`}>
                  {scheme.icon}
                </div>
                <h3 className="font-fredoka font-bold text-xl text-softgray-800 mb-2">
                  {quiz.name}
                </h3>
                <p className="text-softgray-600 text-sm mb-4">
                  {quiz.content}
                </p>
                <div className="inline-flex items-center gap-2 bg-white/80 px-4 py-2 rounded-full font-bold text-softgray-700 text-sm">
                  <HelpCircle className="w-4 h-4" />
                  <span>{quiz.questions.length} Questions</span>
                </div>
              </Link>
            );
          })}
        </div>

      </div>



      {/* Bottom CTA - Book a Session Button */}
      <section className="mt-12 mb-8 text-center">
        <Link
          href="/appointment"
          className="inline-flex items-center gap-3 px-8 py-4 bg-blueberry-500 hover:bg-blueberry-600 active:bg-blueberry-700 text-white font-fredoka font-bold text-xl rounded-2xl border-4 border-blueberry-600 shadow-chunky hover:shadow-chunky-hover active:shadow-none active:translate-y-1 transition-all"
        >
          <Calendar className="w-6 h-6" />
          Book a Session
        </Link>
        <p className="text-softgray-500 text-sm mt-4">
          Schedule time with a science expert
        </p>
      </section>

      {/* Context-Aware UI Companion - Unified Component */}
      <ContextAwareUI
        onMessageSent={(message: string) => console.log("Message sent:", message)}
        onModeChange={(mode: "text" | "audio" | "video") => console.log("Mode changed:", mode)}
      />
    </div>
  );
}
