export default function ChatPage() {
  return (
    <div className="min-h-full flex flex-col animate-fade-in">
      {/* Chat Header */}
      <header className="sticky top-0 z-10 bg-sand-100/80 backdrop-blur-md border-b border-sand-200 px-6 py-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="heading-lg">Messages</h1>
            <p className="caption">3 unread conversations</p>
          </div>
          <button className="btn-secondary !p-3 !min-w-[44px] !min-h-[44px]">
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z" />
            </svg>
          </button>
        </div>
      </header>

      {/* Chat List */}
      <div className="flex-1 p-4 space-y-2">
        {[1, 2, 3, 4, 5].map((i) => (
          <button
            key={i}
            className="w-full flex items-center gap-4 p-4 rounded-xl bg-white border border-sand-200 hover:bg-sand-50 transition-colors text-left active:scale-[0.99]"
          >
            {/* Avatar */}
            <div className="relative flex-shrink-0">
              <div className="w-12 h-12 rounded-full bg-sage-200 flex items-center justify-center">
                <span className="text-lg font-medium text-sage-700">U{i}</span>
              </div>
              {i <= 2 && (
                <span className="absolute -bottom-0.5 -right-0.5 w-4 h-4 bg-green-500 border-2 border-white rounded-full" />
              )}
            </div>

            {/* Content */}
            <div className="flex-1 min-w-0">
              <div className="flex items-center justify-between mb-1">
                <h3 className="font-semibold text-slate-800 truncate">User {i}</h3>
                <span className="caption text-xs">{i}h ago</span>
              </div>
              <p className="body-text text-sm truncate">
                This is a preview of the latest message in this conversation...
              </p>
            </div>

            {/* Unread Badge */}
            {i <= 3 && (
              <span className="flex-shrink-0 w-5 h-5 bg-sage-500 text-white text-xs font-medium rounded-full flex items-center justify-center">
                {i}
              </span>
            )}
          </button>
        ))}
      </div>

      {/* Search Bar (Fixed at bottom on mobile, hidden on desktop if sidebar has it) */}
      <div className="p-4 bg-white border-t border-sand-200 md:hidden">
        <div className="relative">
          <svg 
            className="absolute left-4 top-1/2 -translate-y-1/2 w-5 h-5 text-slate-400" 
            fill="none" 
            stroke="currentColor" 
            viewBox="0 0 24 24"
          >
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
          </svg>
          <input
            type="text"
            placeholder="Search conversations..."
            className="input-field !pl-12"
          />
        </div>
      </div>
    </div>
  );
}