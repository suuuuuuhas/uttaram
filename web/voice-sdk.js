// Sarvam's voice package, bundled so the site needs no other server for its scripts.
// Build: npm install @sarvam/voice-agents-sdk@0.0.42 esbuild@0.28.2 (in this folder), then
// npx esbuild voice-sdk.js --bundle --minify --drop:console --format=esm --outfile=../app/static/voice-sdk.js
import { BrowserAudioInterface, ConversationAgent, InteractionType } from "@sarvam/voice-agents-sdk/browser";

// The package builds its microphone script from text, which this site's safety rules block.
// The same few lines are served as a file instead.
class Microphone extends BrowserAudioInterface {
  async loadWorklet(context) {
    await context.audioWorklet.addModule("/static/capture.js");
  }
}

export { ConversationAgent, InteractionType, Microphone };
