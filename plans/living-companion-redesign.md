# Living Companion Interface Redesign Plan

## Overview

This plan outlines the redesign of the chat interface to a **multi-participant conference** interface with animated avatars and video support.

## Key Design Principle: Multi-Participant Conference

The interface supports **multiple agents and participants** joining the conference. Each participant displays:
- **Camera OFF**: Animated avatar/mascot with speaking animation
- **Camera ON**: Their live video feed

## Architecture Diagram

```mermaid
graph TB
    subgraph LivingCompanion
        subgraph ConferenceArea
            PA[Participant 1 - Agent]
            PB[Participant 2 - User]
            PC[Participant N - Others]
        end
        
        subgraph ParticipantDisplay
            AV[Animated Avatar - when camera off]
            VF[Video Feed - when camera on]
        end
        
        CH[Chat History]
        TI[Text Input]
    end
    
    subgraph LiveKit
        LK[LiveKit Room]
        AT[Audio Tracks]
        VT[Video Tracks]
    end
    
    PA --> AV
    PA --> VF
    PB --> AV
    PB --> VF
    AT --> LK
    VT --> LK
```

## Component Structure

### 1. ConferenceArea Component

**Location:** `src/web/components/ConferenceArea.tsx`

**Purpose:** Container for all participants in the conference

**Features:**
- Displays all connected participants (agents and users)
- Auto-updates when participants join/leave
- **Expandable with smooth Framer Motion animations**
- Grid layout that adapts to participant count
- Each participant shows avatar OR video based on camera state
- **Video feeds grow larger when conference area expands**

**Expandable Behavior:**
- User can drag or click to expand/collapse the conference area
- Smooth width transition using Framer Motion `animate` prop
- Grid items scale proportionally with container size
- Chat history area shrinks/expands accordingly

**Layout States:**

| State | Conference Width | Grid Columns | Participant Size |
|-------|------------------|--------------|------------------|
| Collapsed | 40% | 2 | Small (120px) |
| Default | 50% | 2-3 | Medium (180px) |
| Expanded | 70% | 3-4 | Large (240px) |
| Fullscreen | 100% | 4-6 | Extra Large (320px) |

**Animation Implementation:**
```typescript
// Framer Motion animation for conference area
const conferenceVariants = {
  collapsed: { width: '40%' },
  default: { width: '50%' },
  expanded: { width: '70%' },
  fullscreen: { width: '100%' }
};

// Grid item animation
const participantVariants = {
  small: { scale: 1 },
  medium: { scale: 1.2 },
  large: { scale: 1.5 },
  xlarge: { scale: 2 }
};
```

**Layout:**
```
┌─────────────────────────────────────────────────┐
│  Conference Area (Expandable)                   │
│  ┌─────────────┐  ┌─────────────┐               │
│  │  🤖 Agent   │  │  👤 User    │  ...          │
│  │  (avatar)   │  │  (video)    │               │
│  │  Speaking...│  │             │               │
│  └─────────────┘  └─────────────┘               │
│                                                 │
│  [Expand] [Collapse] [Fullscreen] buttons       │
└─────────────────────────────────────────────────┘
```

### 2. ParticipantDisplay Component

**Location:** `src/web/components/ParticipantDisplay.tsx`

**Purpose:** Display a single participant with avatar OR video

**Features:**
- Shows animated avatar when camera is OFF
- Shows live video feed when camera is ON
- Displays participant name/identity
- Shows speaking indicator when participant is talking

**States:**

| Camera State | Display | Animation |
|--------------|---------|-----------|
| OFF | Animated Avatar | Mouth animates when speaking |
| ON | Live Video Feed | Border highlights when speaking |

### 3. RobotMascot Component

**Location:** `src/web/components/RobotMascot.tsx`

**Purpose:** Animated robot avatar for participants without camera

**Features:**
- SVG-based robot illustration with Vitamin palette colors
- **Animated mouth** that moves when the participant is speaking
- Idle floating animation using Framer Motion
- Different robot designs for different participants (agent vs user)

**Animation States:**
- `idle`: Gentle floating up/down
- `speaking`: Mouth animation synced to audio level
- `listening`: Slight tilt

### 4. VideoFeed Component

**Location:** `src/web/components/VideoFeed.tsx`

**Purpose:** Display participant's live video feed

**Features:**
- Live video from participant's camera
- Speaking indicator (border glow)
- Name overlay
- Smooth transition when camera toggles

### 5. ChatHistory Component

**Location:** `src/web/components/ChatHistory.tsx`

**Purpose:** Display conversation history alongside conference

**Features:**
- Bubble-gum style message bubbles
- Spring physics on new message arrival
- Scrollable history with smooth scroll
- User and AI message differentiation

### 6. TextInput Component

**Location:** `src/web/components/TextInput.tsx`

**Purpose:** Text input area for typing messages

**Features:**
- Always visible
- Pill-shaped input field
- Camera toggle button
- Send button

**Layout:**
```
┌────────────────────────────────────────────┐
│ [Text Input: Type a message...] [📹] [➤]  │
└────────────────────────────────────────────┘
```

## Auto-Connect Behavior

**Key Requirement:** When the user joins, the interface automatically connects to the LiveKit room and shows all participants.

### Auto-Connect Flow

```mermaid
sequenceDiagram
    participant U as User
    participant LC as LivingCompanion
    participant LK as LiveKit
    participant A as Agent
    
    U->>LC: Opens page
    LC->>LC: Auto-fetch token
    LC->>LK: Connect to room
    LK->>A: Agent already connected
    A->>LC: Agent presence detected
    LC->>U: Show conference with agent
    Note over LC: Agent shows animated avatar
    Note over LC: User can enable camera
```

### Participant Presence

1. **Agent Joins:**
   - Shows animated robot avatar (camera usually off for agents)
   - Mouth animates when agent speaks
   - Name displayed below avatar

2. **User Joins:**
   - Shows animated avatar by default (camera off)
   - User can toggle camera to show video feed
   - Mouth animates when user speaks (if camera off)

3. **Multiple Participants:**
   - Grid layout adapts to number of participants
   - Each participant has their own display area
   - All participants can see each other

## Visual Representation

### Desktop Layout (Left: Conference | Right: Chat | Bottom: Input)

```
┌────────────────────────────────────┬────────────────────────────────────┐
│                                    │  Chat History (scrollable)         │
│  Conference Area                   │  ┌──────────────────────────────┐  │
│  ┌───────────────┐  ┌───────────┐  │  │ [Agent 1]: Hello! How can   │  │
│  │   🤖          │  │   📹      │  │  │ I help you today?           │  │
│  │  /___\        │  │  [Video]  │  │  │                              │  │
│  │  \   /        │  │           │  │  │ [User]: I have a question   │  │
│  │   \_/         │  │           │  │  │ about...                     │  │
│  │  Agent 1      │  │  User     │  │  │                              │  │
│  │  ● Speaking   │  │           │  │  │ [Agent 2]: Let me help...   │  │
│  └───────────────┘  └───────────┘  │  │                              │  │
│                                    │  │ ...                          │  │
│                                    │  └──────────────────────────────┘  │
├────────────────────────────────────┴────────────────────────────────────┤
│  [Type a message...] [📹 Toggle Camera] [🎤 Toggle Mic] [➤ Send]       │
└─────────────────────────────────────────────────────────────────────────┘
```

### Mobile Layout (Stacked: Conference Top | Chat Middle | Input Bottom)

```
┌─────────────────────────────────────┐
│  Conference Area                    │
│  ┌─────────────┐  ┌─────────────┐   │
│  │   🤖        │  │   📹        │   │
│  │  Agent 1    │  │  User       │   │
│  └─────────────┘  └─────────────┘   │
├─────────────────────────────────────┤
│  Chat History (scrollable)          │
│  ┌───────────────────────────────┐  │
│  │ [Agent 1]: Hello!             │  │
│  │ [User]: I have a question...  │  │
│  └───────────────────────────────┘  │
├─────────────────────────────────────┤
│  [Type...] [📹] [🎤] [➤]           │
└─────────────────────────────────────┘
```

### Layout Specifications

| Element | Position | Behavior |
|---------|----------|----------|
| Conference Area | Left side (desktop) / Top (mobile) | Flexible height |
| Chat History | Right side (desktop) / Middle (mobile) | Scrollable, fills available space |
| Text Input | Fixed at bottom | Always visible |

## State Management

### Conference State Store

**Location:** `src/web/hooks/useConferenceStore.ts`

```typescript
interface ConferenceState {
  participants: Participant[];
  localParticipant: LocalParticipant;
  isConnecting: boolean;
  isConnected: boolean;
  error: string | null;
  
  // Actions
  connect: () => Promise<void>;
  disconnect: () => void;
  toggleCamera: () => void;
  toggleMic: () => void;
}

interface Participant {
  identity: string;
  name: string;
  hasCamera: boolean;
  hasMic: boolean;
  isSpeaking: boolean;
  videoTrack?: VideoTrack;
  audioTrack?: AudioTrack;
}
```

### Chat History Store

**Location:** `src/web/hooks/useChatStore.ts`

```typescript
interface ChatState {
  messages: Message[];
  addMessage: (message: Message) => void;
}

interface Message {
  id: string;
  sender: string;
  content: string;
  timestamp: Date;
  isAgent: boolean;
}
```

## LiveKit Integration

### Token Service

**Location:** `src/web/lib/tokenService.ts`

```typescript
export async function fetchToken(identity: string): Promise<string> {
  const response = await fetch('/api/token', {
    method: 'POST',
    body: JSON.stringify({ identity }),
  });
  return response.json().token;
}
```

### Room Connection

```typescript
const room = new Room();

// Auto-connect on mount
useEffect(() => {
  const connect = async () => {
    const token = await fetchToken('user-' + Date.now());
    await room.connect(process.env.NEXT_PUBLIC_LIVEKIT_URL, token);
    
    // Set up event listeners
    room.on(RoomEvent.ParticipantConnected, handleParticipantJoined);
    room.on(RoomEvent.ParticipantDisconnected, handleParticipantLeft);
    room.on(RoomEvent.ActiveSpeakerChanged, handleSpeakerChange);
  };
  
  connect();
}, []);
```

## Implementation Phases

### Phase 1: Core Components
- Create `ConferenceArea` component with grid layout
- Create `ParticipantDisplay` component with avatar/video toggle
- Create `RobotMascot` component with animated mouth

### Phase 2: Chat Integration
- Create `ChatHistory` component with message bubbles
- Create `TextInput` component with camera toggle
- Connect to message state

### Phase 3: LiveKit Integration
- Implement auto-connect on page load
- Handle participant join/leave events
- Handle speaking indicators
- Implement camera toggle for local user

### Phase 4: Polish
- Add Framer Motion animations
- Add error states
- Add loading indicators
- Test with multiple participants

## Technical Constraints

- Use Framer Motion for all animations
- Use LiveKit for real-time communication
- Use Zustand for state management
- Next.js 14 with App Router
- Tailwind CSS with Vitamin palette
- 18px+ typography for readability
