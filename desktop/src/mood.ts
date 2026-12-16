/** What the cat feels, read from words. Kept apart from the 3D so it can be tested. */
export type Mood = 'neutral' | 'happy' | 'laugh' | 'love' | 'curious' | 'thinking' | 'focused' | 'surprised' | 'sad' | 'worried' | 'angry'

/** Used only for words the AI did not write, which come without an expression. First match wins, so bad news outranks the polite words around it. */
const SAID: [Mood, RegExp][] = [
  ['laugh', /😂|🤣|😹|\bha(ha)+\b|\bjust kidding\b|\bjoke\b/i],
  ['worried', /⚠|\b(careful|warning|suspicious|tampered|risky|at risk|danger\w*|watch out|don't reply)\b|எச்சரிக்கை|கவனம்/i],
  ['sad', /\b(sorry|unfortunately|couldn't|could not|can't|cannot|failed|failure|wasn't|not connected|not available|blocked|no longer|went wrong|didn't work|limit is used up)\b|மன்னி|முடியவில்லை/i],
  ['love', /❤|💙|😻|🥰|\b(love you|you're welcome|my pleasure|always here for you|proud of you)\b|நன்றி/i],
  ['surprised', /😮|😲|\b(wow|whoa|amazing|incredible|no way|surprising\w*|unbelievable)\b|ஆஹா/i],
  ['happy', /🎉|\b(good (morning|afternoon|evening|luck)|congrat\w*|well done|great job|i'm awake|glad|happy to hear)\b|வணக்கம்|வாழ்த்து/i], // not for routine things like "opened"
  ['curious', /\?\s*$|\b(shall i|should i|would you like|want me to|which one)\b/i],
]
/** How the cat reacts to what Chief says. */
const HEARD: [Mood, RegExp][] = [
  ['love', /\b(love you|thank(s| you)|good (cat|boy|girl)|cute|sweet|you're the best|best cat)\b|நன்றி/i],
  ['laugh', /\bha(ha)+\b|\b(lol|funny|tell me a joke)\b|😂|🤣/i],
  ['happy', /\b(good (morning|afternoon|evening|job|work)|well done|awesome|you're (great|smart))\b|வணக்கம்|சூப்பர்/i],
  ['sad', /\b(bad cat|stupid|useless|not working|not doing well|hate you|shut up|i'm (sad|tired|sick|stressed))\b/i],
  ['surprised', /\b(wow|oh my god|guess what|i (passed|won|got))\b/i],
]
const ASKED = /\b(?:(?:make|show|do|give|put on|be|look|act)\b.*?\b(happy|smil\w*|laugh\w*|lov\w*|sad|cry\w*|angry|mad|surpris\w*|shock\w*|curious|think\w*|worr\w*|scared|normal|neutral)\b|^\W*(smile|laugh)\W*$)/i
const NAMED: [RegExp, Mood][] = [[/^(happy|smil)/, 'happy'], [/^laugh/, 'laugh'], [/^lov/, 'love'], [/^(sad|cry)/, 'sad'], [/^(angry|mad)/, 'angry'], [/^(surpris|shock)/, 'surprised'], [/^curious/, 'curious'], [/^think/, 'thinking'], [/^(worr|scared)/, 'worried'], [/^(normal|neutral)/, 'neutral']]

const first = (list: [Mood, RegExp][], text: string) => list.find(([, words]) => words.test(text))?.[0] ?? null
export const moodOfSpeech = (text: string) => first(SAID, text)
export const moodOfChief = (text: string) => first(HEARD, text)
/** "Show me a happy face": a short request for an expression. */
export function moodAskedFor(text: string): Mood | null {
  const word = text.split(/\s+/).length <= 9 && (ASKED.exec(text)?.slice(1).find(Boolean) ?? '').toLowerCase()
  return word ? (NAMED.find(([start]) => start.test(word))?.[1] ?? null) : null
}

export const COLORS: Record<string, string> = { red: '#ff2418', orange: '#ff7a1a', yellow: '#ffd21f', gold: '#ffb52e', green: '#19ff6a', cyan: '#1fe0ff', blue: '#1d9bff', purple: '#b03bff', violet: '#b03bff', pink: '#ff4fa3', white: '#cfe4ff' }
const ABOUT_CAT = /\b(colou?r|face|yourself|you|cat|glow|hologram)\b/i
const ABOUT_WORK = /\b(website|site|page|button|background|text|code|css|html|file|folder|app|image|logo|banner|design|slide|car|shirt|dress)\b/i
/** "Turn red", "show your face in purple colour". 'normal' goes back to the mode's own colour. */
export function colorAskedFor(text: string): string | null {
  if (text.split(/\s+/).length > 12 || ABOUT_WORK.test(text)) return null
  const named = new RegExp(`\\b(${Object.keys(COLORS).join('|')})\\b`, 'i').exec(text)?.[1].toLowerCase()
  if (named) return ABOUT_CAT.test(text) || /^\W*(please )?(turn|become|go|be)\b/i.test(text) ? COLORS[named] : null
  return /\b(normal|original|default|usual|old)\b.*\bcolou?r\b/i.test(text) ? 'normal' : null
}

/** The current feeling. Outside the store because only the 3D reads it. */
export const feeling = { color: null as string | null, mood: null as Mood | null, until: 0, held: false }
export function feel(mood: Mood | null, seconds: number, asked = false, now = performance.now()) {
  if (!mood || (feeling.held && !asked && now < feeling.until)) return // an expression Chief asked for is not talked over
  Object.assign(feeling, { mood, until: now + seconds * 1000, held: asked })
}
export const feltNow = (now = performance.now()): Mood | null => (now < feeling.until ? feeling.mood : null)

/** Where each part of the face goes. smile -1..1, brow -1 (raised inside, sad) .. 1 (lowered inside, angry), tilt and nod in radians, round -1 (o) .. 1 (wide). */
export type Face = { smile: number; brow: number; lift: number; squint: number; wide: number; blush: number; tilt: number; nod: number; ears: number; pupil: number; open: number; round: number; gaze: [number, number] }
const face = (f: Partial<Face>): Face => ({ smile: 0, brow: 0, lift: 0, squint: 0, wide: 0, blush: 0, tilt: 0, nod: 0, ears: 0, pupil: 0.24, open: 0, round: 0, gaze: [0, 0], ...f })
export const FACES: Record<Mood, Face> = {
  neutral: face({}),
  happy: face({ smile: 0.32, squint: 0.3, lift: 0.3, blush: 0.2, ears: -0.25, pupil: 0.42 }),
  laugh: face({ smile: 0.45, squint: 0.85, lift: 0.6, blush: 0.3, nod: -0.08, ears: 0.1, pupil: 0.4, open: 0.35, round: 0.2 }),
  love: face({ smile: 0.28, squint: 0.2, lift: 0.4, blush: 0.5, tilt: 0.12, ears: -0.2, pupil: 1 }),
  curious: face({ smile: 0.05, lift: 0.7, wide: 0.35, tilt: 0.2, ears: -0.6, pupil: 0.6 }),
  thinking: face({ smile: 0, brow: 0.3, lift: 0.5, squint: 0.15, tilt: -0.14, nod: -0.08, ears: 0.1, pupil: 0.22, gaze: [0.7, 0.8] }),
  focused: face({ smile: 0, brow: 0.45, lift: -0.2, squint: 0.3, nod: 0.06, ears: -0.35, pupil: 0.16 }),
  surprised: face({ smile: 0, lift: 1, wide: 1, nod: -0.05, ears: -0.7, pupil: 0.14, open: 0.5, round: -1 }),
  sad: face({ smile: -0.9, brow: -1, lift: 0.1, tilt: -0.08, nod: 0.14, ears: 0.8, pupil: 0.85, gaze: [0, -0.5] }),
  worried: face({ smile: -0.45, brow: -0.7, lift: 0.5, wide: 0.45, ears: 0.55, pupil: 0.5 }),
  angry: face({ smile: -0.6, brow: 1, lift: -0.5, squint: 0.3, nod: 0.08, ears: 1, pupil: 0.1 }),
}
