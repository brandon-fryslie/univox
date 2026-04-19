"use client";

import { useState } from "react";
import Link from "next/link";
import { 
  ArrowLeft, 
  Calendar as CalendarIcon, 
  Clock, 
  Mail, 
  User, 
  MessageSquare,
  CheckCircle2,
  Sparkles
} from "lucide-react";

// Appointment config from env (with defaults)
const APPOINTMENT_TITLE = "Book a Science Session";
const APPOINTMENT_DESCRIPTION = "Schedule a one-on-one science learning session with our expert!";
const APPOINTMENT_EMAIL = "contact@univox.com";

// Generate next 14 days for calendar
function generateAvailableDates() {
  const dates = [];
  const today = new Date();
  
  for (let i = 1; i <= 14; i++) {
    const date = new Date(today);
    date.setDate(today.getDate() + i);
    
    // Skip weekends for a more professional feel
    const dayOfWeek = date.getDay();
    if (dayOfWeek !== 0 && dayOfWeek !== 6) {
      dates.push({
        date: date.toISOString().split('T')[0],
        dayName: date.toLocaleDateString('en-US', { weekday: 'short' }),
        dayNum: date.getDate(),
        month: date.toLocaleDateString('en-US', { month: 'short' }),
      });
    }
  }
  
  return dates.slice(0, 10); // Show 10 available days
}

const availableTimes = [
  "9:00 AM", "10:00 AM", "11:00 AM", 
  "1:00 PM", "2:00 PM", "3:00 PM", "4:00 PM"
];

export default function AppointmentPage() {
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [selectedTime, setSelectedTime] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [notes, setNotes] = useState("");
  const [isSubmitted, setIsSubmitted] = useState(false);

  const availableDates = generateAvailableDates();

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    // In a real app, this would submit to an API
    setIsSubmitted(true);
  };

  if (isSubmitted) {
    return (
      <div className="min-h-full py-8 px-4">
        <div className="max-w-xl mx-auto">
          <div className="bg-white rounded-3xl p-8 border-4 border-lime-400 shadow-chunky text-center">
            <div className="w-24 h-24 bg-lime-100 rounded-full flex items-center justify-center mx-auto mb-6">
              <CheckCircle2 className="w-12 h-12 text-lime-600" />
            </div>
            
            <h1 className="font-fredoka text-3xl font-bold text-softgray-800 mb-4">
              Request Received! 🎉
            </h1>
            
            <p className="text-softgray-600 text-lg mb-6">
              Thank you <strong>{name}</strong>! We've received your request for a science session on:
            </p>

            <div className="bg-softgray-50 rounded-2xl p-6 mb-8">
              <div className="flex items-center justify-center gap-2 text-xl font-bold text-blueberry-600 mb-2">
                <CalendarIcon className="w-6 h-6" />
                {selectedDate && new Date(selectedDate).toLocaleDateString('en-US', { 
                  weekday: 'long', 
                  month: 'long', 
                  day: 'numeric' 
                })}
              </div>
              <div className="flex items-center justify-center gap-2 text-lg text-softgray-700">
                <Clock className="w-5 h-5" />
                {selectedTime}
              </div>
            </div>

            <p className="text-softgray-600 mb-6">
              We'll send a confirmation email to <strong>{email}</strong> shortly.
            </p>

            <div className="flex flex-col sm:flex-row gap-4 justify-center">
              <Link
                href="/"
                className="btn-chunky btn-primary inline-flex items-center justify-center gap-2"
              >
                <Sparkles className="w-5 h-5" />
                Back to Home
              </Link>
              <button
                onClick={() => {
                  setIsSubmitted(false);
                  setSelectedDate(null);
                  setSelectedTime(null);
                  setName("");
                  setEmail("");
                  setNotes("");
                }}
                className="btn-chunky btn-tangerine inline-flex items-center justify-center gap-2"
              >
                Book Another
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-full py-8 px-4">
      <div className="max-w-3xl mx-auto">
        {/* Header */}
        <div className="mb-8">
          <Link 
            href="/" 
            className="inline-flex items-center gap-2 text-softgray-500 hover:text-softgray-700 transition-colors mb-4"
          >
            <ArrowLeft className="w-5 h-5" />
            Back to Home
          </Link>
          
          <h1 className="font-fredoka text-2xl md:text-3xl font-bold text-softgray-800">
            {APPOINTMENT_TITLE}
          </h1>
          <p className="text-softgray-600 mt-1">{APPOINTMENT_DESCRIPTION}</p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-6">
          {/* Date Selection */}
          <div className="bg-white rounded-3xl p-6 border-4 border-sunshine-300 shadow-chunky">
            <div className="flex items-center gap-3 mb-4">
              <div className="w-10 h-10 bg-sunshine-400 rounded-xl flex items-center justify-center">
                <CalendarIcon className="w-5 h-5 text-white" />
              </div>
              <h2 className="font-fredoka text-xl font-bold text-softgray-800">
                Select a Date
              </h2>
            </div>
            
            <div className="grid grid-cols-5 gap-2">
              {availableDates.map((date) => (
                <button
                  key={date.date}
                  type="button"
                  onClick={() => setSelectedDate(date.date)}
                  className={`flex flex-col items-center p-3 rounded-2xl border-3 transition-all
                    ${selectedDate === date.date
                      ? "bg-blueberry-100 border-blueberry-400 text-blueberry-700"
                      : "bg-softgray-50 border-softgray-200 hover:bg-sunshine-50 hover:border-sunshine-300"
                    }`}
                >
                  <span className="text-xs font-bold uppercase">{date.dayName}</span>
                  <span className="text-2xl font-fredoka font-bold">{date.dayNum}</span>
                  <span className="text-xs">{date.month}</span>
                </button>
              ))}
            </div>
          </div>

          {/* Time Selection */}
          {selectedDate && (
            <div className="bg-white rounded-3xl p-6 border-4 border-lime-300 shadow-chunky animate-fadeIn">
              <div className="flex items-center gap-3 mb-4">
                <div className="w-10 h-10 bg-lime-400 rounded-xl flex items-center justify-center">
                  <Clock className="w-5 h-5 text-white" />
                </div>
                <h2 className="font-fredoka text-xl font-bold text-softgray-800">
                  Select a Time
                </h2>
              </div>
              
              <div className="grid grid-cols-3 sm:grid-cols-4 gap-3">
                {availableTimes.map((time) => (
                  <button
                    key={time}
                    type="button"
                    onClick={() => setSelectedTime(time)}
                    className={`p-3 rounded-xl border-3 font-bold transition-all
                      ${selectedTime === time
                        ? "bg-blueberry-500 border-blueberry-500 text-white shadow-chunky-sm"
                        : "bg-softgray-50 border-softgray-200 hover:bg-lime-50 hover:border-lime-300"
                      }`}
                  >
                    {time}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Contact Info */}
          {selectedTime && (
            <div className="bg-white rounded-3xl p-6 border-4 border-tangerine-300 shadow-chunky animate-fadeIn">
              <div className="flex items-center gap-3 mb-4">
                <div className="w-10 h-10 bg-tangerine-400 rounded-xl flex items-center justify-center">
                  <User className="w-5 h-5 text-white" />
                </div>
                <h2 className="font-fredoka text-xl font-bold text-softgray-800">
                  Your Information
                </h2>
              </div>
              
              <div className="space-y-4">
                <div>
                  <label className="block font-bold text-softgray-700 mb-2">
                    Your Name
                  </label>
                  <div className="relative">
                    <User className="absolute left-4 top-1/2 -translate-y-1/2 w-5 h-5 text-softgray-400" />
                    <input
                      type="text"
                      required
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Enter your name"
                      className="w-full pl-12 pr-4 py-4 rounded-2xl border-3 border-softgray-200 focus:border-tangerine-400 focus:outline-none font-medium text-lg transition-colors"
                    />
                  </div>
                </div>

                <div>
                  <label className="block font-bold text-softgray-700 mb-2">
                    Email Address
                  </label>
                  <div className="relative">
                    <Mail className="absolute left-4 top-1/2 -translate-y-1/2 w-5 h-5 text-softgray-400" />
                    <input
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="Enter your email"
                      className="w-full pl-12 pr-4 py-4 rounded-2xl border-3 border-softgray-200 focus:border-tangerine-400 focus:outline-none font-medium text-lg transition-colors"
                    />
                  </div>
                </div>

                <div>
                  <label className="block font-bold text-softgray-700 mb-2">
                    What would you like to learn? (Optional)
                  </label>
                  <div className="relative">
                    <MessageSquare className="absolute left-4 top-4 w-5 h-5 text-softgray-400" />
                    <textarea
                      value={notes}
                      onChange={(e) => setNotes(e.target.value)}
                      placeholder="Tell us what science topics you're interested in..."
                      rows={4}
                      className="w-full pl-12 pr-4 py-4 rounded-2xl border-3 border-softgray-200 focus:border-tangerine-400 focus:outline-none font-medium text-lg transition-colors resize-none"
                    />
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Submit Button */}
          {selectedTime && (
            <div className="flex justify-center animate-fadeIn">
              <button
                type="submit"
                disabled={!name || !email}
                className={`btn-chunky btn-primary text-xl inline-flex items-center gap-3 ${
                  !name || !email ? "opacity-50 cursor-not-allowed" : ""
                }`}
              >
                <CheckCircle2 className="w-6 h-6" />
                Book Your Session
              </button>
            </div>
          )}
        </form>

        {/* Contact Info */}
        <div className="mt-12 text-center">
          <p className="text-softgray-500">
            Need help? Contact us at{" "}
            <a 
              href={`mailto:${APPOINTMENT_EMAIL}`}
              className="text-blueberry-500 font-bold hover:underline"
            >
              {APPOINTMENT_EMAIL}
            </a>
          </p>
        </div>
      </div>
    </div>
  );
}
