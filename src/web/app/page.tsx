import Link from "next/link";
import { Rocket, Sparkles, HelpCircle, Target, Calendar } from "lucide-react";
import { defaultQuizzes } from "@/lib/quiz-data";

export default function HomePage() {
  // Get quizzes from environment or use defaults
  const quizzes = defaultQuizzes;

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
        
        {/* Big Start Button */}
        <Link
          href={quizzes.length > 0 ? `/quiz/${quizzes[0].id}` : "/chat"}
          className="btn-chunky btn-primary text-xl inline-flex items-center gap-3"
        >
          <Rocket className="w-7 h-7" />
          Start Quiz!
        </Link>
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

        {/* Additional Options */}
        <div className="mt-8 flex flex-wrap justify-center gap-4">
          <Link
            href="/chat"
            className="btn-chunky btn-tangerine inline-flex items-center gap-3"
          >
            <Sparkles className="w-6 h-6" />
            Ask AI Instead!
          </Link>
          <Link
            href="/appointment"
            className="btn-chunky btn-lime inline-flex items-center gap-3"
          >
            <Calendar className="w-6 h-6" />
            Book a Session
          </Link>
        </div>
      </div>

      {/* Features Section */}
      <section className="mt-12 grid grid-cols-1 md:grid-cols-3 gap-6 max-w-4xl mx-auto">
        <div className="bg-white rounded-3xl p-6 border-4 border-lime-400 shadow-chunky text-center">
          <div className="w-16 h-16 bg-lime-100 rounded-2xl flex items-center justify-center mx-auto mb-4 text-3xl">
            🎯
          </div>
          <h3 className="font-fredoka font-bold text-xl text-softgray-800 mb-2">
            Fun Quizzes
          </h3>
          <p className="text-softgray-600">
            Test your knowledge with interactive science quizzes!
          </p>
        </div>

        <div className="bg-white rounded-3xl p-6 border-4 border-tangerine-400 shadow-chunky text-center">
          <div className="w-16 h-16 bg-tangerine-100 rounded-2xl flex items-center justify-center mx-auto mb-4 text-3xl">
            🤖
          </div>
          <h3 className="font-fredoka font-bold text-xl text-softgray-800 mb-2">
            Ask Anything
          </h3>
          <p className="text-softgray-600">
            Curious about something? Chat with our AI science helper!
          </p>
        </div>

        <div className="bg-white rounded-3xl p-6 border-4 border-blueberry-400 shadow-chunky text-center">
          <div className="w-16 h-16 bg-blueberry-100 rounded-2xl flex items-center justify-center mx-auto mb-4 text-3xl">
            📅
          </div>
          <h3 className="font-fredoka font-bold text-xl text-softgray-800 mb-2">
            Book a Session
          </h3>
          <p className="text-softgray-600">
            Schedule a one-on-one learning session with an expert!
          </p>
        </div>
      </section>

      {/* Bottom CTA */}
      <section className="mt-12 mb-8 text-center">
        <div className="inline-block bg-gradient-to-r from-sunshine-200 via-tangerine-200 to-lime-200 
                        rounded-3xl p-8 border-4 border-white shadow-chunky">
          <h2 className="font-fredoka text-2xl md:text-3xl font-bold text-softgray-800 mb-4">
            Ready to Start Your Adventure?
          </h2>
          <p className="text-softgray-700 mb-6 max-w-md mx-auto">
            Take a quiz, ask questions, or book a session with a science expert!
          </p>
          <div className="flex flex-wrap justify-center gap-4">
            <Link
              href={quizzes.length > 0 ? `/quiz/${quizzes[0].id}` : "/chat"}
              className="btn-chunky btn-primary inline-flex items-center gap-3"
            >
              <Rocket className="w-6 h-6" />
              Start Quiz!
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
}
