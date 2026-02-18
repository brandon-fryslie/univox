import Link from "next/link";
import { Rocket, Sparkles, Brain, Atom, Microscope } from "lucide-react";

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
          Explore amazing science topics, ask curious questions, and discover 
          the wonders of our world! 🌟
        </p>
        
        {/* Big Start Button */}
        <Link
          href="/chat"
          className="btn-chunky btn-primary text-xl inline-flex items-center gap-3"
        >
          <Rocket className="w-7 h-7" />
          Start Exploring!
        </Link>
      </section>

      {/* Question Card Container - Where questions will appear */}
      <div className="question-card-container">
        <div className="text-center mb-6">
          <div className="inline-flex items-center gap-2 bg-blueberry-100 text-blueberry-700 px-4 py-2 rounded-full font-bold mb-4">
            <Sparkles className="w-5 h-5" />
            <span>Sample Question</span>
          </div>
          <h2 className="font-fredoka text-2xl md:text-3xl font-bold text-softgray-800">
            What would you like to learn today?
          </h2>
        </div>

        <p className="text-center text-softgray-600 text-lg mb-8 font-inter">
          Click the buttons below or type your own question to start your science adventure!
        </p>

        {/* Sample Question Buttons */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <Link
            href="/chat"
            className="flex items-center gap-4 p-5 bg-gradient-to-r from-sunshine-100 to-sunshine-200 
                       rounded-2xl border-3 border-sunshine-300 shadow-chunky-sm
                       hover:shadow-chunky hover:-translate-y-1 transition-all active:scale-[0.98]"
          >
            <div className="w-14 h-14 bg-sunshine-400 rounded-xl flex items-center justify-center text-2xl">
              ☀️
            </div>
            <div className="text-left">
              <p className="font-fredoka font-bold text-softgray-800 text-lg">
                Why is the sky blue?
              </p>
              <p className="text-softgray-600 text-sm">Learn about light & atmosphere</p>
            </div>
          </Link>

          <Link
            href="/chat"
            className="flex items-center gap-4 p-5 bg-gradient-to-r from-lime-100 to-lime-200 
                       rounded-2xl border-3 border-lime-300 shadow-chunky-sm
                       hover:shadow-chunky hover:-translate-y-1 transition-all active:scale-[0.98]"
          >
            <div className="w-14 h-14 bg-lime-400 rounded-xl flex items-center justify-center text-2xl">
              🌱
            </div>
            <div className="text-left">
              <p className="font-fredoka font-bold text-softgray-800 text-lg">
                How do plants grow?
              </p>
              <p className="text-softgray-600 text-sm">Discover photosynthesis</p>
            </div>
          </Link>

          <Link
            href="/chat"
            className="flex items-center gap-4 p-5 bg-gradient-to-r from-tangerine-100 to-tangerine-200 
                       rounded-2xl border-3 border-tangerine-300 shadow-chunky-sm
                       hover:shadow-chunky hover:-translate-y-1 transition-all active:scale-[0.98]"
          >
            <div className="w-14 h-14 bg-tangerine-400 rounded-xl flex items-center justify-center text-2xl">
              🦁
            </div>
            <div className="text-left">
              <p className="font-fredoka font-bold text-softgray-800 text-lg">
                Why do animals sleep?
              </p>
              <p className="text-softgray-600 text-sm">Explore animal biology</p>
            </div>
          </Link>

          <Link
            href="/chat"
            className="flex items-center gap-4 p-5 bg-gradient-to-r from-blueberry-100 to-blueberry-200 
                       rounded-2xl border-3 border-blueberry-300 shadow-chunky-sm
                       hover:shadow-chunky hover:-translate-y-1 transition-all active:scale-[0.98]"
          >
            <div className="w-14 h-14 bg-blueberry-400 rounded-xl flex items-center justify-center text-2xl">
              🌊
            </div>
            <div className="text-left">
              <p className="font-fredoka font-bold text-softgray-800 text-lg">
                Where does rain come from?
              </p>
              <p className="text-softgray-600 text-sm">Understand the water cycle</p>
            </div>
          </Link>
        </div>

        {/* Ask Your Own Question Button */}
        <div className="mt-8 text-center">
          <Link
            href="/chat"
            className="btn-chunky btn-tangerine inline-flex items-center gap-3"
          >
            <Brain className="w-6 h-6" />
            Ask Your Own Question!
          </Link>
        </div>
      </div>

      {/* Features Section */}
      <section className="mt-12 grid grid-cols-1 md:grid-cols-3 gap-6 max-w-4xl mx-auto">
        <div className="bg-white rounded-3xl p-6 border-4 border-lime-400 shadow-chunky text-center">
          <div className="w-16 h-16 bg-lime-100 rounded-2xl flex items-center justify-center mx-auto mb-4 text-3xl">
            <Atom className="w-8 h-8 text-lime-600" />
          </div>
          <h3 className="font-fredoka font-bold text-xl text-softgray-800 mb-2">
            Fun Science Facts
          </h3>
          <p className="text-softgray-600">
            Learn amazing facts about the world around you!
          </p>
        </div>

        <div className="bg-white rounded-3xl p-6 border-4 border-tangerine-400 shadow-chunky text-center">
          <div className="w-16 h-16 bg-tangerine-100 rounded-2xl flex items-center justify-center mx-auto mb-4 text-3xl">
            <Microscope className="w-8 h-8 text-tangerine-600" />
          </div>
          <h3 className="font-fredoka font-bold text-xl text-softgray-800 mb-2">
            Ask Anything
          </h3>
          <p className="text-softgray-600">
            Curious about something? Just ask and explore!
          </p>
        </div>

        <div className="bg-white rounded-3xl p-6 border-4 border-blueberry-400 shadow-chunky text-center">
          <div className="w-16 h-16 bg-blueberry-100 rounded-2xl flex items-center justify-center mx-auto mb-4 text-3xl">
            <Sparkles className="w-8 h-8 text-blueberry-600" />
          </div>
          <h3 className="font-fredoka font-bold text-xl text-softgray-800 mb-2">
            Interactive Learning
          </h3>
          <p className="text-softgray-600">
            Engage with interactive lessons and experiments!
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
            Join thousands of curious explorers learning about science every day!
          </p>
          <Link
            href="/chat"
            className="btn-chunky btn-lime inline-flex items-center gap-3"
          >
            <Rocket className="w-6 h-6" />
            Let's Go!
          </Link>
        </div>
      </section>
    </div>
  );
}
