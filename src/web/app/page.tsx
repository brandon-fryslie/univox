export default function HomePage() {
  return (
    <div className="min-h-full p-6 md:p-8 animate-fade-in">
      {/* Header */}
      <header className="mb-8">
        <h1 className="heading-xl mb-2">Welcome Home</h1>
        <p className="body-text">A calm space for mindful interactions</p>
      </header>

      {/* Quick Stats Grid */}
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 mb-8">
        <div className="card">
          <div className="flex items-center gap-3 mb-3">
            <div className="w-10 h-10 rounded-lg bg-sage-100 flex items-center justify-center">
              <svg className="w-5 h-5 text-sage-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
            </div>
            <span className="caption">Active Time</span>
          </div>
          <p className="text-2xl font-bold text-slate-800">2h 15m</p>
        </div>

        <div className="card">
          <div className="flex items-center gap-3 mb-3">
            <div className="w-10 h-10 rounded-lg bg-sage-100 flex items-center justify-center">
              <svg className="w-5 h-5 text-sage-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
              </svg>
            </div>
            <span className="caption">Conversations</span>
          </div>
          <p className="text-2xl font-bold text-slate-800">12</p>
        </div>

        <div className="card">
          <div className="flex items-center gap-3 mb-3">
            <div className="w-10 h-10 rounded-lg bg-sage-100 flex items-center justify-center">
              <svg className="w-5 h-5 text-sage-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
            </div>
            <span className="caption">Tasks Done</span>
          </div>
          <p className="text-2xl font-bold text-slate-800">8/10</p>
        </div>
      </section>

      {/* Main Content Area */}
      <section className="card mb-6">
        <h2 className="heading-md mb-4">Recent Activity</h2>
        <div className="space-y-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="flex items-start gap-4 p-4 rounded-xl bg-sand-50">
              <div className="w-2 h-2 rounded-full bg-sage-500 mt-2 flex-shrink-0" />
              <div className="flex-1">
                <p className="font-medium text-slate-800">Activity item {i}</p>
                <p className="body-text text-sm mt-1">
                  This is a sample activity description to demonstrate the card layout and styling.
                </p>
                <p className="caption mt-2">2 hours ago</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Action Button */}
      <button className="btn-primary w-full md:w-auto">
        <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 6v6m0 0v6m0-6h6m-6 0H6" />
        </svg>
        New Activity
      </button>
    </div>
  );
}