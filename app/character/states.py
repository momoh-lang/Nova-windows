from enum import Enum


class NovaState(Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    EXECUTING = "EXECUTING"
    SPEAKING = "SPEAKING"
    ERROR = "ERROR"
    SLEEPING = "SLEEPING"


STATE_COLORS = {                       # هوية NOVA: بنفسجي/أزرق؛ الأحمر محجوز للخطأ
    NovaState.IDLE: "#A98BFF",
    NovaState.LISTENING: "#6FB1FF",
    NovaState.THINKING: "#B388FF",
    NovaState.EXECUTING: "#8A6CFF",
    NovaState.SPEAKING: "#7CC2FF",
    NovaState.ERROR: "#FF3D5A",
    NovaState.SLEEPING: "#5C6B8A",
}

STATE_LABELS_AR = {
    NovaState.IDLE: "جاهزة",
    NovaState.LISTENING: "بسمعك…",
    NovaState.THINKING: "بفكّر…",
    NovaState.EXECUTING: "بنفّذ…",
    NovaState.SPEAKING: "بتكلّم…",
    NovaState.ERROR: "في مشكلة",
    NovaState.SLEEPING: "نايمة",
}
