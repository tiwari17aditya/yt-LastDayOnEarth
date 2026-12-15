"""Automated AI Voice Commentary Engine for Last Day on Earth gameplay videos.

Provides high-engagement spoken commentary walkthrough personas (Casual, Energetic, Tactical)
synthesized via edge-tts neural voices, timeline audio positioning, broadcast-standard
audio normalization, and sidechain BGM ducking.
"""

import asyncio
import json
import math
import os
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import edge_tts

from src.exceptions import CommentaryError, AudioProcessingError
from src.logging_config import get_logger

logger = get_logger(component="CommentaryEngine")


class CommentaryPersona(str, Enum):
    """Available commentary personas and presentation styles."""
    CASUAL = "casual"         # Warm, conversational, friendly gameplay walkthrough (Style 2 - Recommended)
    SOFT = "soft"             # Soft-spoken, calm, relaxing survival companion (Gentle & Soothing)
    ENERGETIC = "energetic"   # High-excitement, hype gamer, fast reactions (Style 1)
    TACTICAL = "tactical"     # Pro-survival strategist, game mechanics & raid tips (Style 3)


@dataclass
class PersonaConfig:
    """Voice configuration settings for a specific commentary persona."""
    persona: CommentaryPersona
    voice: str
    rate: str
    pitch: str
    volume: str
    description: str


# Expressive V2 Multilingual / Conversational Neural profiles (human prosody, zero robotic pitch shift)
PERSONA_PROFILES: Dict[CommentaryPersona, PersonaConfig] = {
    CommentaryPersona.CASUAL: PersonaConfig(
        persona=CommentaryPersona.CASUAL,
        voice="en-US-BrianMultilingualNeural",
        rate="+0%",
        pitch="+0Hz",
        volume="+0%",
        description="Warm, approachable human gaming companion with natural conversational cadence.",
    ),
    CommentaryPersona.SOFT: PersonaConfig(
        persona=CommentaryPersona.SOFT,
        voice="en-US-AndrewMultilingualNeural",
        rate="-3%",
        pitch="+0Hz",
        volume="-2%",
        description="Calm, soothing, relaxed human survival companion with gentle pacing.",
    ),
    CommentaryPersona.ENERGETIC: PersonaConfig(
        persona=CommentaryPersona.ENERGETIC,
        voice="en-US-AndrewMultilingualNeural",
        rate="+5%",
        pitch="+1Hz",
        volume="+0%",
        description="Upbeat, expressive human creator reaction cadence without shrill distortion.",
    ),
    CommentaryPersona.TACTICAL: PersonaConfig(
        persona=CommentaryPersona.TACTICAL,
        voice="en-US-AndrewMultilingualNeural",
        rate="-1%",
        pitch="-1Hz",
        volume="+0%",
        description="Grounded, confident survival strategist explaining mechanics naturally.",
    ),
}

# Regional high-fidelity neural voices for global multi-language audio dubbing
REGIONAL_VOICE_MAP: Dict[str, Dict[str, str]] = {
    "de": {
        "voice": "de-DE-KillianNeural",
        "name": "German",
        "rate": "+0%",
        "pitch": "+0Hz",
        "volume": "+0%",
    },
    "es": {
        "voice": "es-ES-AlvaroNeural",
        "name": "Spanish",
        "rate": "+0%",
        "pitch": "+0Hz",
        "volume": "+0%",
    },
    "ru": {
        "voice": "ru-RU-DmitryNeural",
        "name": "Russian",
        "rate": "+0%",
        "pitch": "+0Hz",
        "volume": "+0%",
    },
    "fr": {
        "voice": "fr-FR-HenriNeural",
        "name": "French",
        "rate": "+0%",
        "pitch": "+0Hz",
        "volume": "+0%",
    },
    "hi": {
        "voice": os.getenv("REGIONAL_HINGLISH_VOICE", "en-IN-PrabhatNeural"),
        "name": "Hindi / Hinglish",
        "rate": os.getenv("REGIONAL_HINGLISH_RATE", "+2%"),
        "pitch": os.getenv("REGIONAL_HINGLISH_PITCH", "+0Hz"),
        "volume": "+0%",
    },
    "en": {
        "voice": "en-US-BrianMultilingualNeural",
        "name": "English",
        "rate": "+0%",
        "pitch": "+0Hz",
        "volume": "+0%",
    },
}


@dataclass
class CommentaryCue:
    """Represents a timed commentary dialogue entry with optional word-level boundaries."""
    start_time: float
    text: str
    style: CommentaryPersona = CommentaryPersona.CASUAL
    duration: float = 0.0
    audio_path: Optional[Path] = None
    topic: str = ""  # Short chapter heading for YouTube description
    word_timings: List[Dict[str, Any]] = field(default_factory=list)


# Comprehensive pool of procedural commentary dialogue for Last Day on Earth
PROCEDURAL_CASUAL_TOPICS = [
    {
        "category": "inventory",
        "topic": "Storage & Inventory Sorting",
        "text": "I always like to spend a few minutes organizing storage before heading out. Having dedicated chests for raw wood, ores, and weapons saves so much time later.",
    },
    {
        "category": "progression",
        "topic": "Base Evolution & Memories",
        "text": "Looking around this base, remember when this was just a small three-by-three wooden box with a single campfire? We have come such a long way since those early grind sessions.",
    },
    {
        "category": "smelting",
        "topic": "Smelter Fuel Efficiency",
        "text": "Checking in on our smelters. A quick pro tip: turning raw wood into charcoal gives you much higher fuel efficiency than burning plain logs.",
    },
    {
        "category": "defense",
        "topic": "Honeycomb Wall Defense",
        "text": "Expanding our base perimeter today. Upgrading from basic wood to sturdy level two planks makes a huge difference when the daily zombie horde sweeps through.",
    },
    {
        "category": "horde",
        "topic": "Horde Pathing Mechanics",
        "text": "When the daily horde visits, they break two to three outer walls and pass right through. Do not waste stone on outer walls until your inner reinforced core is finished.",
    },
    {
        "category": "combat",
        "topic": "Sneak Attack Melee Strategy",
        "text": "Clearing out the perimeter with sneak attacks here. That triple damage bonus on the first strike saves a ton of weapon durability in the long run.",
    },
    {
        "category": "durability",
        "topic": "Weapon Durability Economy",
        "text": "Always keep an eye on weapon durability. For easy resource zones, craft cheap cleavers or wooden spears. Save your high-damage katanas and machetes for the bunker.",
    },
    {
        "category": "vehicle",
        "topic": "Chopper Motorcycle Assembly",
        "text": "Taking a quick look at the Chopper. Piecing together wheels, the gas tank, and engine parts is always one of the most rewarding milestones in LDoE.",
    },
    {
        "category": "watchtower",
        "topic": "Northern Watchtower & Oak",
        "text": "Once your Chopper is running, hauling the electric generator to the northern watchtower unlocks oak clearings and winter snow zones. It opens up the whole map.",
    },
    {
        "category": "recycler",
        "topic": "Recycler Scrap & Electronics",
        "text": "Our recycler is steadily running. Leveling up electronics and mechanics with spare batteries and broken flashlights is the best route to free copper and steel.",
    },
    {
        "category": "companion",
        "topic": "Canine Companion Breeding",
        "text": "Stopping by the dog crate to feed the pups. Rolling traits like Bloodhound or True Friend gives you an incredible passive boost out in the field.",
    },
    {
        "category": "true_friend",
        "topic": "True Friend Dog Ability",
        "text": "Getting a pup with True Friend takes patience, but having a dog that actually attacks zombies with you and opens secret bunker crawl spaces is unbeatable.",
    },
    {
        "category": "scouting",
        "topic": "Zone Scouting & Minimap Pacing",
        "text": "Pacing ourselves through this zone. You always want to keep one eye glued to the minimap to avoid getting cornered by spitters or roaming packs.",
    },
    {
        "category": "spitters",
        "topic": "Toxic Spitter Evasion",
        "text": "Watch out for toxic spitters! Sidestep the green spit. If you take three hits and get smelly, every zombie across the entire zone starts sprinting right at you.",
    },
    {
        "category": "bunker",
        "topic": "Bunker Alfa Ticket Farming",
        "text": "Stocking up combat tickets for Bunker Alfa. Cashing in green, yellow, and red tickets downstairs remains the most consistent source of military firearms.",
    },
    {
        "category": "wall_trick",
        "topic": "Wall Trick Doorway Technique",
        "text": "Practicing the wall trick on doorway frames is the single biggest ammo saver in LDoE. Time your melee swings right as the zombie strikes the wall.",
    },
    {
        "category": "farm",
        "topic": "Crooked Creek Farm Strategy",
        "text": "Whenever you hit Crooked Creek Farm, remember to sneak past the diseased giants if you want to conserve ammo, and let the saw cutter finish the blue crate quietly.",
    },
    {
        "category": "ravager",
        "topic": "Farm Ravager Boss Tactics",
        "text": "When fighting the Ravager at the farm, simply circle around him when he pauses to spit. He deals zero armor damage as long as you keep moving laterally.",
    },
    {
        "category": "gunsmith",
        "topic": "Gunsmith Weapon Modding",
        "text": "Fine-tuning our weapon mods at the gunsmith bench. Adding red dot optics and expanded magazines transforms even basic pistols into clearing machines.",
    },
    {
        "category": "police",
        "topic": "Blackport PD Wave Defense",
        "text": "Managing resources for the Blackport PD yard. Surviving consecutive waves without burning through all your armor is the secret to scoring purple inspector badges.",
    },
    {
        "category": "winter",
        "topic": "Winter Zone Thermal Prep",
        "text": "Getting our warm fur armor ready for the cold zones. Freezing ruins your attack speed and leaves you vulnerable, so thermal flasks and fur insulation are everything.",
    },
    {
        "category": "oak",
        "topic": "Oak Forest Woodcraft",
        "text": "Heading to the oak clearings. Always bring iron hatchets instead of basic stone ones, because regular tools cannot chop through thick oak trunks.",
    },
    {
        "category": "evolution",
        "topic": "LDoE Game Advancements",
        "text": "Looking back at how far Kefir has developed this game — from basic forest zones to drone combat, laboratory runs, and the settlement — it has been an awesome journey.",
    },
    {
        "category": "settlement",
        "topic": "Settlement Power & Barracks",
        "text": "The settlement system has completely transformed late-game progression. Routing power distribution and upgrading residential barracks gives permanent perks.",
    },
    {
        "category": "crater",
        "topic": "Multiplayer Crater Trading",
        "text": "If you haven't checked out the Crater sector recently, running multiplayer clan contracts and setting up your own shop is such a fun change of pace.",
    },
    {
        "category": "air_drop",
        "topic": "Air Drop Energy Timing",
        "text": "Air drop event tip: when an event triggers, always travel there immediately. If your survivor energy dips under 70, the map often spawns an extra trader or drop.",
    },
    {
        "category": "healer",
        "topic": "Healer Buff Strategy",
        "text": "Never ignore the healer standing near your pickup truck. Grabbing that five percent rare weapon drop buff or full energy refill before a raid gives you a massive edge.",
    },
    {
        "category": "sorting",
        "topic": "Fast-Drop Inventory Sorting",
        "text": "Keeping a designated dump chest near your base entrance saves so much time. Drop everything instantly after a run, and do deep sorting once your crates fill up.",
    },
    {
        "category": "fishing",
        "topic": "Fishing Buffs & Recipes",
        "text": "Hitting the fishing pond with professional rods and burley. Cooking catfish and trout dishes on the kitchen stove gives long-lasting buffs for boss fights.",
    },
    {
        "category": "gear_check",
        "topic": "Armor Conservation Discipline",
        "text": "Discipline with armor saves thousands of cloth and leather. Never chop wood or gather limestone in full tactical armor — keep durability fresh for real danger.",
    },
    {
        "category": "community",
        "topic": "Community Milestone Question",
        "text": "I'm curious to hear where you all are at in your survival journey right now! Are you grinding Bunker Alfa, finishing the Chopper, or building stone walls? Let me know in the comments!",
    },
    {
        "category": "crafting",
        "topic": "Workbench Resource Loops",
        "text": "Keeping our workbenches humming. Crafting thick leather, sewing bandages, and refining iron ensures you never start a mission unprepared.",
    },
    {
        "category": "resupply",
        "topic": "Health & Nutrition Routine",
        "text": "Checking our health bar and nourishment. Eating canned food and drinking water regularly prevents your survivor from slowing down during high-stress runs.",
    },
    {
        "category": "atv",
        "topic": "Late-Game ATV Transmission",
        "text": "Working toward the ATV is the ultimate long-term grind in LDoE. Stocking up car batteries, cogwheels, and transmission cases from the bravo bunker takes real dedication.",
    },
    {
        "category": "bunker_bravo",
        "topic": "Bunker Bravo Radiation Prep",
        "text": "Speaking of Bunker Bravo, radiation suits and anti-rad ampoules are mandatory. The radiation timer forces you to blitz rooms at lightning speed.",
    },
    {
        "category": "motel",
        "topic": "Motel Resource Clears",
        "text": "The motel remains one of the best low-risk loot spots for beginners. You can clear the whole building with just a spear and walk away with easy energy drinks.",
    },
]

PROCEDURAL_ENERGETIC_TOPICS = [
    {
        "category": "hype",
        "topic": "Adrenaline & Action Momentum",
        "text": "Alright survivors, let's keep the momentum going! Checking our gear, stacking the best melee weapons, and staying on high alert!",
    },
    {
        "category": "craft",
        "topic": "Furnace & Production Rush",
        "text": "Look at those furnaces burning! Production never stops on this base — turning raw ore into iron bars 24/7!",
    },
    {
        "category": "combat",
        "topic": "Rapid Zombie Elimination",
        "text": "Spotted spitters and fast biters closing in! Keep moving, don't let them surround you. That sneak attack bonus is so satisfying!",
    },
    {
        "category": "loot",
        "topic": "High-Tier Crate Looting",
        "text": "Opening up these high-tier crates... engine parts, weapon mods, and rare tickets! That is a massive score!",
    },
    {
        "category": "threat",
        "topic": "Noise Meter Threat Alert",
        "text": "Watch the noise meter! In higher zones, making too much racket brings the Big One, and that's an instant reset. Staying light and fast!",
    },
    {
        "category": "clutch",
        "topic": "Bandage Hotkey Clutch Recovery",
        "text": "Down to half health but we've got bandages hotkeyed! Quick heal, reset the fight, and back into action!",
    },
]

PROCEDURAL_TACTICAL_TOPICS = [
    {
        "category": "tactical_rule",
        "topic": "Durability & Weapon Economy",
        "text": "Key survival rule: always calculate weapon durability per enemy encounter. Avoid using firearms on standard roaming zombies — preserve guns for Frenzied Giants.",
    },
    {
        "category": "base_layout",
        "topic": "Honeycomb Perimeter Defense",
        "text": "When building your base layout, implement a honeycomb wall design. The daily horde destroys two to three outer walls, but cannot penetrate your reinforced core.",
    },
    {
        "category": "wall_trick",
        "topic": "Doorframe Wall-Trick Technique",
        "text": "Notice the engagement spacing here. Utilizing door mechanics and wall-tricking eliminates incoming damage entirely, saving both healing items and armor durability.",
    },
    {
        "category": "loot_priority",
        "topic": "High-Value Item Prioritization",
        "text": "Priority loot extracted. Always prioritize red combat tickets, aluminum wire, and factory parts over common limestone and raw pine.",
    },
    {
        "category": "resource_calc",
        "topic": "Energy Travel Calculation",
        "text": "Energy conservation principle: batch your resource runs to adjacent zones to minimize travel energy while maximizing inventory capacity.",
    },
]

# Comprehensive pool of procedural commentary dialogue in authentic conversational Hinglish (Latin / Romanized script)
PROCEDURAL_CASUAL_TOPICS_HINGLISH = [
    {
        "category": "inventory",
        "topic": "Storage & Inventory Sorting",
        "text": "Bahar zone me nikalne se pehle base ke chests organize karna bohot zaroori hai. Wood, ores aur weapons ke alag chests rakhne se bohot time save hota hai.",
    },
    {
        "category": "progression",
        "topic": "Base Evolution & Memories",
        "text": "Apne base ko dekh ke yaad aata hai jab ye sirf ek chhota sa three-by-three wooden box tha ek campfire ke sath. Aaj dekho kitna evolve ho chuka hai apna setup.",
    },
    {
        "category": "smelting",
        "topic": "Smelter Fuel Efficiency",
        "text": "Smelters check karte hain. Ek pro tip dosto: raw wood jalane se behtar hai wood se pehle charcoal banao, uski fuel efficiency bohot zyada hoti hai.",
    },
    {
        "category": "defense",
        "topic": "Honeycomb Wall Defense",
        "text": "Base ka perimeter upgrade kar rahe hain. Level two wooden planks lagane se daily zombie horde ka damage kaafi had tak control ho jata hai.",
    },
    {
        "category": "horde",
        "topic": "Horde Pathing Mechanics",
        "text": "Daily horde jab aati hai toh outer walls tod ke nikal jati hai. Isliye jab tak inner core strong na ho, outer boundary pe stone waste mat karna.",
    },
    {
        "category": "combat",
        "topic": "Sneak Attack Melee Strategy",
        "text": "Sneak attack karke perimeter clear karte hain. First strike pe 3x triple damage milta hai, jisse weapons ki durability bohot lambi chalti hai.",
    },
    {
        "category": "durability",
        "topic": "Weapon Durability Economy",
        "text": "Weapon durability hamesha manage karni chahiye. Easy zones me cheap cleaver ya wooden spear use karo, katana aur guns bunker ke Frenzied Giants ke liye bacha ke rakho.",
    },
    {
        "category": "vehicle",
        "topic": "Chopper Motorcycle Assembly",
        "text": "Chopper par ek nazar dalte hain. Wheels, gas tank aur engine parts assemble karke bike complete karna LDoE ka sabse satisfying milestone hai.",
    },
    {
        "category": "watchtower",
        "topic": "Northern Watchtower & Oak",
        "text": "Chopper banne ke baad generator ko northern watchtower le jao. Wahan watchtower activate karte hi oak clearings aur winter snow zones unlock ho jate hain.",
    },
    {
        "category": "recycler",
        "topic": "Recycler Scrap & Electronics",
        "text": "Recycler continuous chal raha hai. Old batteries aur broken flashlights daal ke electronics level upgrade karo, free copper aur steel lene ka ye best tarika hai.",
    },
    {
        "category": "companion",
        "topic": "Canine Companion Breeding",
        "text": "Dog crate me puppies ko feed karte hain. Dogs breed karke Bloodhound ya True Friend traits milna field me bohot bada passive advantage deta hai.",
    },
    {
        "category": "true_friend",
        "topic": "True Friend Dog Ability",
        "text": "True Friend dog milne me time lagta hai, par jab dog zombies par attack karta hai aur bunker ke secret vents kholta hai, toh maza aa jata hai.",
    },
    {
        "category": "scouting",
        "topic": "Zone Scouting & Minimap Pacing",
        "text": "Minimap par hamesha nazar rakho. Achanak spitters ya roaming zombie packs se ghirne se bachne ke liye position maintain karna bohot zaroori hai.",
    },
    {
        "category": "spitters",
        "topic": "Toxic Spitter Evasion",
        "text": "Toxic spitters se door raho guys! Green spit ko side-step karo. Agar teen baar spit lag gaya toh survivor se smell aane lagti hai aur saare zombies sprint karne lagte hain.",
    },
    {
        "category": "bunker",
        "topic": "Bunker Alfa Ticket Farming",
        "text": "Bunker Alfa ke combat tickets stock kar rahe hain. Green, yellow aur red tickets exchange karke military weapons aur tactical gear paane ka ye best source hai.",
    },
    {
        "category": "wall_trick",
        "topic": "Wall Trick Doorway Technique",
        "text": "Doorway ke peeche wall trick practice karna LDoE me ammo bachane ka sabse bada secret hai. Zombie ke attack ke theek baad melee swing karo bina damage liye.",
    },
    {
        "category": "farm",
        "topic": "Crooked Creek Farm Strategy",
        "text": "Crooked Creek Farm me ammo conserve karne ke liye Diseased Giants se bachke sneak karo, aur saw cutter se blue crate araam se bina shor ke kholo.",
    },
    {
        "category": "ravager",
        "topic": "Farm Ravager Boss Tactics",
        "text": "Farm ke Ravager boss se ladte waqt jab wo spit karne ke liye ruke, toh uske charon taraf circle ghumo. Lateral movement se wo zero damage deta hai.",
    },
    {
        "category": "gunsmith",
        "topic": "Gunsmith Weapon Modding",
        "text": "Gunsmith bench par weapons mod kar rahe hain. Red dot optics aur extended magazines lagate hi basic pistols bhi dangerous clearing weapons ban jati hain.",
    },
    {
        "category": "police",
        "topic": "Blackport PD Wave Defense",
        "text": "Blackport PD yard ke liye prep. Consecutive waves survive karke bina armor waste kiye purple inspector badges nikalna main strategy hai.",
    },
    {
        "category": "winter",
        "topic": "Winter Zone Thermal Prep",
        "text": "Cold zones ke liye warm fur armor ready hai. Freezing se attack speed slow ho jati hai, isliye thermal flasks aur fur suits mandatory hain.",
    },
    {
        "category": "oak",
        "topic": "Oak Forest Woodcraft",
        "text": "Oak zones me hamesha iron hatchet leke jao. Regular stone hatchet se oak trees cut nahi hote, isliye iron tools zaroori hain.",
    },
    {
        "category": "healer",
        "topic": "Healer Buff Strategy",
        "text": "Truck ke paas khade healer ko kabhi mat bhoolo. Five percent rare weapon drop buff ya full energy refill kisi bhi raid se pehle solid boost deta hai.",
    },
    {
        "category": "sorting",
        "topic": "Fast-Drop Inventory Sorting",
        "text": "Base ke entrance par ek dump chest rakhna bohot helpful rehta hai. Zone se aate hi sara samaan turant drop karo aur baad me araam se sort karo.",
    },
    {
        "category": "gear_check",
        "topic": "Armor Conservation Discipline",
        "text": "Armor waste mat karo. Basic resource gathering ke time full tactical armor mat pehno, durability ko hamesha serious combat ke liye bacha ke rakho.",
    },
    {
        "category": "community",
        "topic": "Community Milestone Question",
        "text": "Aapka LDoE me current goal kya hai dosto? Bunker Alfa grind kar rahe ho, Chopper assemble kar rahe ho, ya stone base bana rahe ho? Comments me zaroor batana!",
    },
]

PROCEDURAL_ENERGETIC_TOPICS_HINGLISH = [
    {
        "category": "hype",
        "topic": "Adrenaline & Action Momentum",
        "text": "Chalo survivors, full energy ke sath aage badhte hain! Best melee weapons equip hain aur full alert pe play kar rahe hain!",
    },
    {
        "category": "craft",
        "topic": "Furnace & Production Rush",
        "text": "Dekho furnaces full speed me chal rahe hain! Base ki production 24/7 on hai, iron bars lagatar ban rahe hain!",
    },
    {
        "category": "combat",
        "topic": "Rapid Zombie Elimination",
        "text": "Spitters aur fast biters close aa rahe hain! Move karte raho, ghirna nahi hai. Sneak attack ka hit kya zabardast laga!",
    },
    {
        "category": "loot",
        "topic": "High-Tier Crate Looting",
        "text": "Ye high tier crate open karte hain... engine parts, weapon mods aur tickets! Kya kamaal ki loot mili hai!",
    },
    {
        "category": "clutch",
        "topic": "Bandage Hotkey Clutch Recovery",
        "text": "Health thodi kam hui par bandages quick slot me hain! Turant heal kiya aur fight me wapas clutch entry!",
    },
]

PROCEDURAL_TACTICAL_TOPICS_HINGLISH = [
    {
        "category": "tactical_rule",
        "topic": "Durability & Weapon Economy",
        "text": "Golden survival rule: har enemy encounter par weapon durability calculate karo. Normal zombies par guns waste mat karo, firearms sirf Frenzied Giants ke liye hain.",
    },
    {
        "category": "base_layout",
        "topic": "Honeycomb Perimeter Defense",
        "text": "Base design me honeycomb layout use karein. Daily horde outer do-teen walls destroy karti hai par reinforced core tak kabhi nahi pahunch sakti.",
    },
    {
        "category": "wall_trick",
        "topic": "Doorframe Wall-Trick Technique",
        "text": "Doorframe ke sath engagement spacing dekho. Perfect timing se wall trick karke incoming damage zero ho jata hai aur medical supplies bach jati hain.",
    },
    {
        "category": "loot_priority",
        "topic": "High-Value Item Prioritization",
        "text": "Priority loot extract kiya. Common raw wood aur stone ki jagah hamesha red combat tickets, aluminum wire aur factory parts ko inventory me space do.",
    },
]


class CommentaryEngine:
    """Orchestrates script synthesis, voice generation, timeline alignment, and audio ducking."""

    def __init__(self, temp_dir: Path = Path("temp/commentary")) -> None:
        self.temp_dir = temp_dir
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.last_cues: List[CommentaryCue] = []
        self.primary_language: str = "hi"

    def get_persona_config(
        self,
        persona: CommentaryPersona,
        language: str = "en",
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
    ) -> PersonaConfig:
        """Retrieve voice parameters for a specific persona and language."""
        base_profile = PERSONA_PROFILES.get(persona, PERSONA_PROFILES[CommentaryPersona.CASUAL])
        target_lang = (language or "en").lower().strip()

        if target_lang in ("hi", "hinglish"):
            target_voice = voice or os.getenv("REGIONAL_HINGLISH_VOICE", "en-IN-PrabhatNeural")
            target_rate = rate or os.getenv("REGIONAL_HINGLISH_RATE", "+2%")
            target_pitch = pitch or os.getenv("REGIONAL_HINGLISH_PITCH", "+0Hz")
            return PersonaConfig(
                persona=persona,
                voice=target_voice,
                rate=target_rate,
                pitch=target_pitch,
                volume=base_profile.volume,
                description=f"Hinglish ({persona.value}) human-cadence companion voice",
            )

        return PersonaConfig(
            persona=persona,
            voice=voice or base_profile.voice,
            rate=rate or base_profile.rate,
            pitch=pitch or base_profile.pitch,
            volume=base_profile.volume,
            description=base_profile.description,
        )

    def generate_script(
        self,
        events: Optional[List[Any]] = None,
        duration: float = 900.0,
        episode_number: Optional[int] = None,
        persona: CommentaryPersona = CommentaryPersona.CASUAL,
        min_cue_interval: float = 25.0,
        language: str = "hi",
    ) -> List[CommentaryCue]:
        """Synthesizes high-engagement, domain-grounded LDoE commentary cues matching video duration.
        
        Dynamically distributes cues across the timeline with comfortable breathing room,
        grounding dialogue in detected gameplay events or procedural survival walkthrough topics.
        Supports both English and authentic Hinglish dialogue.
        Ensures continuous, interactive commentary during roaming and free-play downtime.
        """
        ep_label = f"Episode {episode_number}" if episode_number else "our survival series"
        cues: List[CommentaryCue] = []
        is_hinglish = (language or "en").lower().strip() in ("hi", "hinglish")

        # 1. Intro Hook (starts at 2.0s)
        if is_hinglish:
            if persona == CommentaryPersona.SOFT:
                intro_text = (
                    f"Hey survivors, welcome back to Last Day on Earth. Aaj {ep_label} me hum ek relaxed aur steady pace me "
                    "base routine handle karenge, supplies organize karenge aur wasteland me safe zone explore karenge. Shanti se survive karte hain."
                )
                intro_topic = "Soothing Intro & Base Routine"
            elif persona == CommentaryPersona.CASUAL:
                intro_text = (
                    f"Hey survivors, welcome back to Last Day on Earth! Aaj {ep_label} me hum base optimize karenge, "
                    "essential supplies stock karenge, aur wasteland explore karenge. Dekhte hain aaj ka run kaisa rehta hai!"
                )
                intro_topic = "Introduction & Base Prep"
            elif persona == CommentaryPersona.ENERGETIC:
                intro_text = (
                    f"Kese ho survivors! Swagat hai Last Day on Earth ke {ep_label} me! Aaj full action hone wala hai, "
                    "zombies ko pelenge aur base defense test karenge. Chalo shuru karte hain!"
                )
                intro_topic = "High-Energy Intro & Objectives"
            else:  # TACTICAL
                intro_text = (
                    f"Welcome survivors. Ye hai Last Day on Earth ka {ep_label}. Aaj ka mission hai resource economy, "
                    "defense optimization aur risk-managed clearing. Let's execute the strategy."
                )
                intro_topic = "Strategic Mission Briefing"
        else:
            if persona == CommentaryPersona.SOFT:
                intro_text = (
                    f"Hey everyone, welcome back to Last Day on Earth. This is {ep_label}, and today we're taking a relaxed, "
                    "steady pace through our base routine, organizing supplies, and heading out into the wasteland. Let's get comfortable and get to it."
                )
                intro_topic = "Soothing Intro & Base Routine"
            elif persona == CommentaryPersona.CASUAL:
                intro_text = (
                    f"Hey everyone, welcome back to Last Day on Earth! In {ep_label}, we're diving into base optimization, "
                    "stocking up on essential survival supplies, and heading out into the wasteland. Let's see what we can accomplish today."
                )
                intro_topic = "Introduction & Base Prep"
            elif persona == CommentaryPersona.ENERGETIC:
                intro_text = (
                    f"What is up survivors! Welcome back to Last Day on Earth, {ep_label}! Today we are gearing up, "
                    "raiding deep into zombie territory, and testing our base defenses. Let's get right into it!"
                )
                intro_topic = "High-Energy Intro & Objectives"
            else:  # TACTICAL
                intro_text = (
                    f"Welcome survivors. This is {ep_label} of our Last Day on Earth strategic walkthrough. "
                    "Today's focus is resource economy, defense optimization, and risk-managed clearing."
                )
                intro_topic = "Strategic Mission Briefing"

        cues.append(CommentaryCue(start_time=2.0, text=intro_text, style=persona, topic=intro_topic))

        # 2. Outro Hook (starts ~20-22s before end)
        outro_time = max(15.0, duration - 22.0)
        if is_hinglish:
            if persona == CommentaryPersona.SOFT:
                outro_text = (
                    "Thank you so much aaj ka calm aur relaxed episode dekhne ke liye. Agar ye walkthrough pasand aaya toh please like karein, "
                    "channel subscribe karein aur apne suggestions comments me share karein. Take care, milte hain agle video me."
                )
            elif persona == CommentaryPersona.CASUAL:
                outro_text = (
                    "Aaj ka episode dekhne ke liye thank you so much dosto! Agar walkthrough pasand aaya toh video ko like karo, "
                    "subscribe karo daily survival updates ke liye, aur comments me batao aapka favorite base setup. Milte hain agle episode me!"
                )
            elif persona == CommentaryPersona.ENERGETIC:
                outro_text = (
                    "Kya dhamakedar raid thi guys! Agar maza aaya toh like thoko, daily guides ke liye subscribe karo "
                    "aur comments me batao: aapka favorite weapon kaunsa hai? Catch you in the next one!"
                )
            else:  # TACTICAL
                outro_text = (
                    "Ye tha aaj ka tactical gameplay. Aise aur LDoE strategy guides ke liye subscribe karein "
                    "aur apne doubts comments me drop karein. Stay sharp out there."
                )
        else:
            if persona == CommentaryPersona.SOFT:
                outro_text = (
                    "Thank you so much for relaxing and spending some time with me on today's episode. If you enjoyed this calm walkthrough, "
                    "please leave a gentle like, subscribe to keep following our survival progress, and let me know your thoughts down below. "
                    "Take care, and see you next time."
                )
            elif persona == CommentaryPersona.CASUAL:
                outro_text = (
                    "Thanks so much for hanging out and watching today's episode! If you enjoyed this walkthrough, "
                    "please drop a thumbs up, subscribe to follow the journey, and drop a comment below with your favorite survival setup. "
                    "Catch you all in the next one!"
                )
            elif persona == CommentaryPersona.ENERGETIC:
                outro_text = (
                    "What a run! Drop a like if you enjoyed today's raid, hit that subscribe button for daily survival guides, "
                    "and let me know in the comments: what's your go-to bunker weapon? See you in the next one!"
                )
            else:  # TACTICAL
                outro_text = (
                    "That concludes today's tactical breakdown. Remember to subscribe for more in-depth LDoE raid guides, "
                    "and leave your questions in the comments below. Stay sharp out there."
                )
        outro_cue = CommentaryCue(start_time=round(outro_time, 1), text=outro_text, style=persona, topic="Episode Recap & Outro")

        # 3. Middle Dialogue Cues (continuous pacing across video timeline)
        if duration >= 45.0:
            usable_start = 25.0
            usable_end = outro_time - 20.0

            # Step 1: Collect detected gameplay events if provided
            event_cues: List[CommentaryCue] = []
            if events:
                last_ev_time = 0.0
                for ev in events:
                    ev_time = getattr(ev, "start_time", None)
                    if ev_time is None or not (usable_start <= ev_time <= usable_end):
                        continue

                    if last_ev_time > 0 and (ev_time - last_ev_time < min_cue_interval):
                        continue

                    ev_type = getattr(ev, "action_type", getattr(ev, "event_type", "nav"))
                    ev_desc = getattr(ev, "description", "")

                    cue_text, cue_topic = self._format_event_cue(ev_type, ev_desc, persona, language=language)
                    event_cues.append(
                        CommentaryCue(
                            start_time=float(ev_time),
                            text=cue_text,
                            style=persona,
                            topic=cue_topic,
                        )
                    )
                    last_ev_time = float(ev_time)

            # Combine intro, event cues, and outro to identify silence gaps
            anchor_cues = [cues[0]] + event_cues + [outro_cue]
            anchor_cues.sort(key=lambda c: c.start_time)

            # Step 2: Fill gaps continuously so roaming/free time has active strategy/advancement talk
            if is_hinglish:
                procedural_topics = (
                    PROCEDURAL_CASUAL_TOPICS_HINGLISH
                    if persona in (CommentaryPersona.CASUAL, CommentaryPersona.SOFT)
                    else PROCEDURAL_ENERGETIC_TOPICS_HINGLISH
                    if persona == CommentaryPersona.ENERGETIC
                    else PROCEDURAL_TACTICAL_TOPICS_HINGLISH
                )
            else:
                procedural_topics = (
                    PROCEDURAL_CASUAL_TOPICS
                    if persona in (CommentaryPersona.CASUAL, CommentaryPersona.SOFT)
                    else PROCEDURAL_ENERGETIC_TOPICS
                    if persona == CommentaryPersona.ENERGETIC
                    else PROCEDURAL_TACTICAL_TOPICS
                )

            final_cues: List[CommentaryCue] = [anchor_cues[0]]
            topic_idx = 0

            for i in range(len(anchor_cues) - 1):
                c_prev = anchor_cues[i]
                c_next = anchor_cues[i + 1]

                # Estimated speech duration of preceding cue (~8 seconds)
                prev_finish = c_prev.start_time + 8.0
                gap = c_next.start_time - prev_finish

                # If gap permits dialogue with natural breather, insert procedural commentary
                if gap >= (min_cue_interval + 4.0):
                    num_inserts = int(gap // (min_cue_interval + 3.0))
                    if num_inserts > 0:
                        interval = gap / (num_inserts + 1)
                        for k in range(1, num_inserts + 1):
                            insert_time = round(prev_finish + (interval * k), 1)
                            if insert_time <= usable_end:
                                item = procedural_topics[topic_idx % len(procedural_topics)]
                                topic_idx += 1
                                final_cues.append(
                                    CommentaryCue(
                                        start_time=insert_time,
                                        text=item["text"],
                                        style=persona,
                                        topic=item.get("topic", "Survival Strategy"),
                                    )
                                )

                final_cues.append(c_next)

            cues = final_cues
        else:
            cues.append(outro_cue)

        # Survivor Privacy Protection & natural spoken normalization:
        # Never read gamer tag aloud; normalize abbreviations so TTS sounds fluid and caption-aligned.
        for c in cues:
            if "adistar656" in c.text.lower():
                c.text = re.sub(r"(?i)\badistar656\b", "survivor", c.text)
            c.text = self._prepare_speech_text(c.text)

        # Sort cues strictly chronologically
        cues.sort(key=lambda c: c.start_time)
        return cues

    @staticmethod
    def _prepare_speech_text(text: str) -> str:
        """Normalizes acronyms/symbols into natural spoken words so voice and captions align 1:1."""
        cleaned = re.sub(r"\badistar656\b", "survivor", text or "", flags=re.IGNORECASE)
        cleaned = re.sub(r"\bLDoE\b", "Last Day on Earth", cleaned)
        cleaned = re.sub(r"#(\d+)", r"Episode \1", cleaned)
        cleaned = re.sub(r"\s*&\s*", " and ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    def humanize_cues_with_gemini(
        self,
        cues: List[CommentaryCue],
        language: str = "hi",
        persona: CommentaryPersona = CommentaryPersona.CASUAL,
        gemini_api_key: Optional[str] = None,
        gemini_model: str = "gemini-2.5-flash",
    ) -> List[CommentaryCue]:
        """Rewrites scripted cues into spontaneous human creator voiceover if Gemini API is configured."""
        api_key = gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        if not cues or not api_key or api_key == "your-gemini-api-key-here" or len(api_key) <= 10:
            return cues

        try:
            from google import genai
            client = genai.Client(api_key=api_key)
            lang_label = "natural Indian Hinglish (conversational Latin/English mix)" if language in ("hi", "hinglish") else "natural conversational American English"
            raw_list = [c.text for c in cues]
            prompt = (
                f"You are a chill, relatable gaming YouTuber recording live commentary over 'Last Day on Earth: Survival' gameplay in {lang_label}.\n"
                f"Persona style: {persona.value}.\n"
                f"Rewrite each line so it sounds 100% like an authentic human talking naturally on a microphone—never robotic or stiff.\n"
                f"Rules:\n"
                f"- Use contractions, casual flow, natural commas, and subtle pause punctuation ('...', '—').\n"
                f"- Keep all event names, episode numbers, and call-to-action intents (like/subscribe on the last line) intact.\n"
                f"- NEVER output the word 'adistar656'. Refer to the player as 'survivor' or 'we'.\n"
                f"- Return a strict JSON array of exact length {len(raw_list)}.\n"
                f"Input lines:\n{json.dumps(raw_list, ensure_ascii=False)}"
            )
            resp = client.models.generate_content(model=gemini_model, contents=prompt)
            raw_out = (getattr(resp, "text", "") or "").strip()
            if raw_out.startswith("```"):
                raw_out = re.sub(r"^```(?:json)?\s*", "", raw_out)
                raw_out = re.sub(r"\s*```$", "", raw_out)
            parsed = json.loads(raw_out)
            if isinstance(parsed, list) and len(parsed) == len(cues):
                for idx, rewritten in enumerate(parsed):
                    txt = self._prepare_speech_text(str(rewritten))
                    if txt:
                        cues[idx].text = txt
                logger.info(f"Polished {len(cues)} commentary cues with natural human prosody via Gemini")
        except Exception as e:
            logger.debug(f"Skipping Gemini script humanizer ({e}); using native conversational templates.")
        return cues

    def _format_event_cue(
        self,
        event_type: str,
        description: str,
        persona: CommentaryPersona,
        language: str = "en",
    ) -> Tuple[str, str]:
        """Adapts a gameplay event into natural human gamer reaction and returns (dialogue_text, topic_heading)."""
        desc_clean = description.strip() if description else "this objective"
        ev_type = (event_type or "").lower()
        is_hinglish = (language or "en").lower().strip() in ("hi", "hinglish")

        if is_hinglish:
            if persona in (CommentaryPersona.CASUAL, CommentaryPersona.SOFT):
                if any(k in ev_type for k in ["combat", "fight", "attack", "kill"]):
                    return (
                        f"Wait... yahan enemy spot kiya, {desc_clean}. Araam se khelte hain, damage avoid karke armor bachana hai honestly.",
                        "Combat & Defense Strategy",
                    )
                elif any(k in ev_type for k in ["craft", "smelt", "furnace", "workshop", "build"]):
                    return (
                        f"Chalo, workbenches aur production check karte hain... {desc_clean}. Materials ready rakhna kaafi kaam aata hai.",
                        "Crafting & Smelting Queue",
                    )
                elif any(k in ev_type for k in ["loot", "crate", "chest", "storage"]):
                    return (
                        f"Okay, ye stash open karke dekhte hain... {desc_clean}. Upgrades ke liye bilkul aisi hi items chahiye thin yaar.",
                        "High-Value Loot Recovery",
                    )
                elif any(k in ev_type for k in ["defense", "base", "wall", "spike"]):
                    return (
                        f"Thoda base security pe focus kar lete hain—{desc_clean}. Horde aane se pehle walls strong rakhna hi best hai.",
                        "Base Defense & Fortifications",
                    )
                else:
                    return (
                        f"Chalo, ab aage badhte hain... {desc_clean}. Bas alert rehna hai aur health full rakhni hai.",
                        "Wasteland Exploration",
                    )
            elif persona == CommentaryPersona.ENERGETIC:
                if any(k in ev_type for k in ["combat", "fight", "attack", "kill"]):
                    return (
                        f"Oh snap—zombies aa gaye! {desc_clean}! Chalo turant clear karte hain inhe!",
                        "High-Intensity Combat",
                    )
                elif any(k in ev_type for k in ["loot", "crate", "chest"]):
                    return (
                        f"Arre waah, zabardast loot: {desc_clean}! Yaar, ye toh pure value mil gayi!",
                        "Loot Crate Opening",
                    )
                else:
                    return (
                        f"Full speed se aage badhte hain: {desc_clean}! Let's see kya milta hai!",
                        "Fast-Paced Zone Push",
                    )
            else:  # TACTICAL
                return (
                    f"Alright, dhyan se dekho: {desc_clean}. Yahan spacing maintain karke weapon durability bachani padegi.",
                    "Tactical Objective Execution",
                )

        if persona in (CommentaryPersona.CASUAL, CommentaryPersona.SOFT):
            if any(k in ev_type for k in ["combat", "fight", "attack", "kill"]):
                return (
                    f"Okay, hold on—got movement right here, {desc_clean}. Let's take our time and dodge cleanly so we don't shred our armor.",
                    "Combat & Defense Strategy",
                )
            elif any(k in ev_type for k in ["craft", "smelt", "furnace", "workshop", "build"]):
                return (
                    f"Checking in on production here... {desc_clean}. Honestly, keeping benches running makes the next raid way smoother.",
                    "Crafting & Smelting Queue",
                )
            elif any(k in ev_type for k in ["loot", "crate", "chest", "storage"]):
                return (
                    f"Ooh, let's crack open this stash: {desc_clean}. That's literally the kind of gear we've been hunting for.",
                    "High-Value Loot Recovery",
                )
            elif any(k in ev_type for k in ["defense", "base", "wall", "spike"]):
                return (
                    f"Let's shore up the perimeter—{desc_clean}. Putting work into these walls always saves us when the horde hits.",
                    "Base Defense & Fortifications",
                )
            else:
                return (
                    f"Alright, moving onto {desc_clean} now. Keeping an eye on health and watching the minimap.",
                    "Wasteland Exploration",
                )
        elif persona == CommentaryPersona.ENERGETIC:
            if any(k in ev_type for k in ["combat", "fight", "attack", "kill"]):
                return (
                    f"Whoa—zombies closing in! {desc_clean}! Let's take them out quick before we get boxed in!",
                    "High-Intensity Combat",
                )
            elif any(k in ev_type for k in ["loot", "crate", "chest"]):
                return (
                    f"Oh nice! Look at this drop: {desc_clean}! Honestly, that's huge value right there!",
                    "Loot Crate Opening",
                )
            else:
                return (
                    f"Pushing straight into {desc_clean}—let's see what we run into!",
                    "Fast-Paced Zone Push",
                )
        else:  # TACTICAL
            return (
                f"Alright, here's the play for {desc_clean}. Watch our spacing closely and don't waste weapon hits.",
                "Tactical Objective Execution",
            )

    async def _synthesize_single_cue(
        self,
        cue: CommentaryCue,
        config: PersonaConfig,
        output_path: Path,
        max_retries: int = 2,
    ) -> float:
        """Synthesizes text to an MP3 file via edge-tts capturing exact WordBoundary timings."""
        meta_path = output_path.with_suffix(".wb.jsonl")
        for attempt in range(max_retries + 1):
            try:
                communicate = edge_tts.Communicate(
                    text=cue.text,
                    voice=config.voice,
                    rate=config.rate,
                    pitch=config.pitch,
                    volume=config.volume,
                    boundary="WordBoundary",
                )
                try:
                    await asyncio.wait_for(
                        communicate.save(str(output_path), metadata_fname=str(meta_path)),
                        timeout=25.0,
                    )
                except TypeError:
                    # Compatibility fallback if a test mock overrides save() with single-arg signature
                    await asyncio.wait_for(communicate.save(str(output_path)), timeout=25.0)

                cue.word_timings = self._parse_word_boundaries(meta_path)
                dur = self._probe_audio_duration(output_path)
                cue.duration = dur
                cue.audio_path = output_path
                return dur
            except Exception as e:
                if attempt < max_retries:
                    logger.warning(
                        f"edge-tts attempt {attempt+1}/{max_retries+1} failed for cue: {e}. Retrying...",
                        extra_data={"text_preview": cue.text[:40]},
                    )
                    await asyncio.sleep(1.0)
                else:
                    logger.warning(
                        f"Failed to synthesize cue after {max_retries+1} attempts: {e}",
                        extra_data={
                            "operation": "synthesize_cue",
                            "component": "CommentaryEngine",
                            "root_cause": str(e),
                            "recovery_action": "Skipping failed dialogue cue; timeline will proceed seamlessly.",
                            "status": "DEGRADED",
                            "text_preview": cue.text[:50],
                        },
                    )
                    cue.audio_path = None
                    cue.duration = 0.0
                    cue.word_timings = []
                    return 0.0
            finally:
                if meta_path.exists():
                    meta_path.unlink(missing_ok=True)

    @staticmethod
    def _parse_word_boundaries(meta_path: Path) -> List[Dict[str, Any]]:
        """Parses edge-tts WordBoundary JSON-lines metadata into second-based word timings."""
        if not meta_path or not meta_path.exists():
            return []
        timings: List[Dict[str, Any]] = []
        try:
            for line in meta_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                if item.get("type") in ("WordBoundary", "SentenceBoundary"):
                    # edge-tts emits 100-nanosecond ticks -> divide by 1e7 for exact seconds
                    offset_s = round(float(item.get("offset", 0)) / 10_000_000.0, 3)
                    dur_s = round(float(item.get("duration", 0)) / 10_000_000.0, 3)
                    txt = str(item.get("text", "")).strip()
                    if txt:
                        timings.append({"text": txt, "offset": offset_s, "duration": max(0.05, dur_s)})
        except Exception as e:
            logger.debug(f"Could not parse word boundary metadata {meta_path}: {e}")
        return timings

    @staticmethod
    def align_cues_to_audio_durations(
        cues: List[CommentaryCue],
        total_duration: Optional[float] = None,
        min_gap: float = 0.5,
    ) -> List[CommentaryCue]:
        """De-overlaps cues using measured audio durations so PCM tracks and captions never collide."""
        if not cues:
            return cues
        cues.sort(key=lambda c: c.start_time)
        prev_end = 0.0
        for cue in cues:
            if cue.start_time < prev_end:
                cue.start_time = round(prev_end, 3)
            dur = cue.duration if (cue.duration and cue.duration > 0) else 0.0
            if total_duration is not None and cue.start_time + dur > total_duration:
                dur = max(0.0, round(total_duration - cue.start_time, 3))
                cue.duration = dur
            prev_end = cue.start_time + dur + (min_gap if dur > 0 else 0.0)
        return cues

    @staticmethod
    def shift_cues_and_events(
        cues: Optional[List[CommentaryCue]],
        events: Optional[List[Any]],
        offset_seconds: float,
    ) -> None:
        """Shifts cues and gameplay events forward when bumper intro or Premiere slate is prepended."""
        if offset_seconds <= 0.0:
            return
        if cues:
            for cue in cues:
                cue.start_time = round(cue.start_time + offset_seconds, 3)
        if events:
            for ev in events:
                if hasattr(ev, "start_time"):
                    ev.start_time = round(float(ev.start_time) + offset_seconds, 3)
                if hasattr(ev, "end_time"):
                    ev.end_time = round(float(ev.end_time) + offset_seconds, 3)

    @staticmethod
    def chunk_cue_to_phrases(
        cue: CommentaryCue,
        max_words: int = 8,
        max_chars: int = 56,
    ) -> List[Tuple[float, float, str]]:
        """Splits a commentary cue into phrase chunks locked to WordBoundary timestamps."""
        dur = cue.duration if (cue.duration and cue.duration > 0) else max(3.0, len(cue.text.split()) * 0.38)
        base_start = max(0.0, float(cue.start_time))

        # 1. Exact WordBoundary-locked chunking when telemetry exists
        w_timings = getattr(cue, "word_timings", None) or []
        if w_timings:
            phrases: List[Tuple[float, float, str]] = []
            buf: List[Dict[str, Any]] = []
            cur_len = 0
            for wt in w_timings:
                word = str(wt.get("text", "")).strip()
                if not word:
                    continue
                next_len = cur_len + len(word) + (1 if buf else 0)
                if buf and (len(buf) >= max_words or next_len > max_chars):
                    p_start = round(base_start + float(buf[0]["offset"]), 3)
                    last_end = float(buf[-1]["offset"]) + float(buf[-1]["duration"])
                    # Bridge neatly up to the start of next word to avoid flicker
                    p_end = round(base_start + max(last_end, float(wt["offset"])), 3)
                    phrases.append((p_start, p_end, " ".join(x["text"] for x in buf)))
                    buf = [wt]
                    cur_len = len(word)
                else:
                    buf.append(wt)
                    cur_len = next_len
            if buf:
                p_start = round(base_start + float(buf[0]["offset"]), 3)
                last_end = max(float(buf[-1]["offset"]) + float(buf[-1]["duration"]), dur)
                p_end = round(base_start + min(last_end, dur + 0.15), 3)
                phrases.append((p_start, max(p_start + 0.25, p_end), " ".join(x["text"] for x in buf)))
            if phrases:
                return phrases

        # 2. Clean proportional fallback when word timings are absent (e.g. offline unit mocks)
        words = cue.text.split()
        if len(words) <= max_words and len(cue.text) <= max_chars:
            return [(round(base_start, 3), round(base_start + dur, 3), cue.text)]

        chunks: List[List[str]] = []
        cur: List[str] = []
        for w in words:
            cand = " ".join(cur + [w])
            if cur and (len(cur) >= max_words or len(cand) > max_chars):
                chunks.append(cur)
                cur = [w]
            else:
                cur.append(w)
        if cur:
            chunks.append(cur)

        total_words = max(1, sum(len(c) for c in chunks))
        cursor = base_start
        fallback_phrases: List[Tuple[float, float, str]] = []
        for ch in chunks:
            slice_dur = dur * (len(ch) / float(total_words))
            fallback_phrases.append((round(cursor, 3), round(cursor + slice_dur, 3), " ".join(ch)))
            cursor += slice_dur
        return fallback_phrases

    def _probe_audio_duration(self, audio_path: Path) -> float:
        """Extracts exact audio duration in seconds using ffprobe."""
        cmd = [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return float(res.stdout.strip())
        except Exception as e:
            logger.warning(f"Could not probe audio duration for {audio_path}: {e}")
            return 3.0

    async def synthesize_all_cues_async(
        self,
        cues: List[CommentaryCue],
        persona: CommentaryPersona = CommentaryPersona.CASUAL,
        language: str = "en",
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
    ) -> List[CommentaryCue]:
        """Asynchronously synthesizes all commentary audio cues."""
        config = self.get_persona_config(persona, language=language, voice=voice, rate=rate, pitch=pitch)
        for idx, cue in enumerate(cues):
            cue_file = self.temp_dir / f"cue_{language}_{persona.value}_{idx:03d}.mp3"
            dur = await self._synthesize_single_cue(cue, config, cue_file)
            if dur > 0.0:
                logger.info(
                    f"Generated {language.upper()} {persona.value} commentary cue #{idx+1} ({dur:.2f}s) at offset {cue.start_time:.1f}s"
                )
        return cues

    def synthesize_all_cues(
        self,
        cues: List[CommentaryCue],
        persona: CommentaryPersona = CommentaryPersona.CASUAL,
        language: str = "en",
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
    ) -> List[CommentaryCue]:
        """Synchronous wrapper for synthesize_all_cues_async."""
        return asyncio.run(
            self.synthesize_all_cues_async(
                cues=cues,
                persona=persona,
                language=language,
                voice=voice,
                rate=rate,
                pitch=pitch,
            )
        )

    def build_timeline_commentary_track(
        self,
        cues: List[CommentaryCue],
        total_duration: float,
        output_path: Path,
        sample_rate: int = 44100,
    ) -> Path:
        """Assembles all timed commentary cues into a continuous master audio track with exact silence gaps."""
        output_path.parent.mkdir(parents=True, exist_ok=True)

        valid_cues = [c for c in cues if c.audio_path and c.audio_path.exists()]
        if not valid_cues:
            raise CommentaryError(
                operation="build_timeline_commentary_track",
                root_cause="No synthesized audio cues available to assemble master track.",
                recovery_action="Check edge-tts network connection or synthesis logs.",
                file_path=str(output_path),
            )

        # Convert each MP3 cue to 44100Hz mono WAV
        wav_cues: List[Tuple[float, Path, float]] = []
        for idx, cue in enumerate(valid_cues):
            wav_path = self.temp_dir / f"cue_{idx:03d}.wav"
            cmd = [
                "ffmpeg", "-y",
                "-i", str(cue.audio_path),
                "-ar", str(sample_rate),
                "-ac", "1",
                str(wav_path),
            ]
            try:
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                dur = self._probe_audio_duration(wav_path)
                wav_cues.append((cue.start_time, wav_path, dur))
            except Exception as fe:
                logger.warning(f"Failed to transcode cue #{idx} to WAV: {fe}")
                continue

        if not wav_cues:
            raise CommentaryError(
                operation="build_timeline_commentary_track",
                root_cause="All cue WAV transcodes failed.",
                file_path=str(output_path),
            )

        # Build full master timeline using Python standard wave module
        total_samples = int(total_duration * sample_rate)
        master_pcm = bytearray(total_samples * 2)  # 16-bit mono = 2 bytes per sample

        for start_t, wav_p, dur in wav_cues:
            start_sample = int(start_t * sample_rate)
            if start_sample >= total_samples:
                continue

            try:
                with wave.open(str(wav_p), "rb") as wf:
                    cue_pcm = wf.readframes(wf.getnframes())

                end_sample = min(total_samples, start_sample + len(cue_pcm) // 2)
                bytes_to_copy = (end_sample - start_sample) * 2
                master_pcm[start_sample * 2 : start_sample * 2 + bytes_to_copy] = cue_pcm[:bytes_to_copy]
            except Exception as we:
                logger.warning(f"Error reading PCM from {wav_p}: {we}")
                continue

        master_wav = self.temp_dir / "master_commentary.wav"
        with wave.open(str(master_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(master_pcm)

        # Encode master to high-quality AAC/M4A
        encode_cmd = [
            "ffmpeg", "-y",
            "-i", str(master_wav),
            "-c:a", "aac",
            "-b:a", "192k",
            str(output_path),
        ]
        subprocess.run(encode_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        logger.info(f"Master commentary audio track assembled: {output_path} ({total_duration:.1f}s)")
        return output_path

    def mix_commentary_with_bgm(
        self,
        commentary_audio: Path,
        bgm_audio: Path,
        output_audio_path: Path,
        raw_game_audio: Optional[Path] = None,
        ducking_ratio: float = 3.5,
        voice_volume_boost_db: str = "+1dB",
        bgm_volume_db: str = "-22dB",
        duration: Optional[float] = None,
    ) -> Path:
        """Applies gentle acoustic EQ, loudness normalization, and dynamic sidechain compression for soft, warm voice."""
        output_audio_path.parent.mkdir(parents=True, exist_ok=True)

        # Studio human vocal EQ: subtle chest warmth + presence clarity while preserving vocal air up to 13.5kHz
        soft_voice_filter = (
            f"highpass=f=85,lowpass=f=13500,"
            f"equalizer=f=190:t=q:w=1.1:g=1.5,"
            f"equalizer=f=4500:t=q:w=1.2:g=1.2,"
            f"volume={voice_volume_boost_db},loudnorm=I=-16:TP=-1.5:LRA=11"
        )

        audio_codec = "libmp3lame" if output_audio_path.suffix.lower() == ".mp3" else "aac"
        if raw_game_audio and raw_game_audio.exists():
            filtergraph = (
                f"[1:a]{soft_voice_filter},asplit=2[voice_sc][voice_mix];"
                f"[0:a]volume={bgm_volume_db}[bg_soft];"
                f"[bg_soft][voice_sc]sidechaincompress=threshold=0.02:ratio={ducking_ratio}:attack=100:release=700[bg_ducked];"
                f"[2:a]volume=-22dB[game_low];"
                f"[bg_ducked][voice_mix][game_low]amix=inputs=3:normalize=0:duration=first:dropout_transition=2,aformat=sample_rates=44100:channel_layouts=stereo[aout]"
            )
            cmd = [
                "ffmpeg", "-y",
                "-i", str(bgm_audio),
                "-i", str(commentary_audio),
                "-i", str(raw_game_audio),
                "-filter_complex", filtergraph,
                "-map", "[aout]",
                "-c:a", audio_codec,
                "-b:a", "256k",
            ]
        else:
            filtergraph = (
                f"[1:a]{soft_voice_filter},asplit=2[voice_sc][voice_mix];"
                f"[0:a]volume={bgm_volume_db}[bg_soft];"
                f"[bg_soft][voice_sc]sidechaincompress=threshold=0.02:ratio={ducking_ratio}:attack=100:release=700[bg_ducked];"
                f"[bg_ducked][voice_mix]amix=inputs=2:normalize=0:duration=first:dropout_transition=2,aformat=sample_rates=44100:channel_layouts=stereo[aout]"
            )
            cmd = [
                "ffmpeg", "-y",
                "-i", str(bgm_audio),
                "-i", str(commentary_audio),
                "-filter_complex", filtergraph,
                "-map", "[aout]",
                "-c:a", audio_codec,
                "-b:a", "256k",
            ]

        if duration:
            cmd.extend(["-t", str(duration)])
        cmd.append(str(output_audio_path))

        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        logger.info(f"Commentary mixed with ducked BGM successfully: {output_audio_path}")
        return output_audio_path

    def normalize_pure_voice_track(
        self,
        raw_voice_audio: Path,
        output_audio_path: Path,
        volume_boost_db: str = "+1dB",
    ) -> Path:
        """Applies warm acoustic EQ and loudness normalization (-16 LUFS) to pure spoken audio."""
        output_audio_path.parent.mkdir(parents=True, exist_ok=True)
        soft_voice_filter = (
            f"highpass=f=85,lowpass=f=13500,"
            f"equalizer=f=190:t=q:w=1.1:g=1.5,"
            f"equalizer=f=4500:t=q:w=1.2:g=1.2,"
            f"volume={volume_boost_db},loudnorm=I=-16:TP=-1.5:LRA=11,"
            f"aformat=sample_rates=44100:channel_layouts=stereo"
        )
        cmd = [
            "ffmpeg", "-y",
            "-i", str(raw_voice_audio),
            "-filter:a", soft_voice_filter,
            "-c:a", "libmp3lame" if output_audio_path.suffix.lower() == ".mp3" else "aac",
            "-b:a", "192k",
            str(output_audio_path),
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            logger.info(f"Normalized pure voice commentary track: {output_audio_path}")
            return output_audio_path
        except Exception as e:
            logger.warning(f"Loudnorm failed ({e}); falling back to copying raw commentary track.")
            shutil.copy2(str(raw_voice_audio), str(output_audio_path))
            return output_audio_path

    def generate_subtitles(
        self,
        cues: List[CommentaryCue],
        output_path: Path,
        events: Optional[List[Any]] = None,
    ) -> Path:
        """Generates synchronized ASS subtitles and closed-caption SRT files for commentary dialogue.

        Renders stylish, highly readable subtitles for spoken gameplay walkthrough cues
        along with unobtrusive action badges for game events at 1920x1080 canvas resolution.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)

        ass_header = (
            "[Script Info]\n"
            "Title: Last Day on Earth Spoken Commentary Subtitles\n"
            "ScriptType: v4.00+\n"
            "PlayResX: 1920\n"
            "PlayResY: 1080\n"
            "ScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Commentary,Arial,42,&H00FFFFFF,&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,3.0,1.5,2,80,80,48,1\n"
            "Style: ActionBadge,Arial,32,&H0000E5FF,&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,2.0,1.0,8,40,40,32,1\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )

        def format_ass_time(seconds: float) -> str:
            hrs = int(seconds // 3600)
            mins = int((seconds % 3600) // 60)
            secs = seconds % 60
            return f"{hrs:01d}:{mins:02d}:{secs:05.2f}"

        def format_srt_time(seconds: float) -> str:
            hrs = int(seconds // 3600)
            mins = int((seconds % 3600) // 60)
            secs = int(seconds % 60)
            millis = int(round((seconds - int(seconds)) * 1000))
            return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"

        ass_lines = [ass_header]
        srt_entries: List[str] = []
        srt_idx = 1

        # 1. Spoken commentary dialogue cues (phrase-chunked using WordBoundary timings)
        for cue in cues:
            phrases = self.chunk_cue_to_phrases(cue, max_words=10, max_chars=72)
            for start_t, end_t, phrase_txt in phrases:
                start_ass = format_ass_time(start_t)
                end_ass = format_ass_time(end_t)
                ass_lines.append(f"Dialogue: 1,{start_ass},{end_ass},Commentary,,0,0,0,,{{\\fad(120,120)}}{phrase_txt}\n")

                start_srt = format_srt_time(start_t)
                end_srt = format_srt_time(end_t)
                srt_entries.append(f"{srt_idx}\n{start_srt} --> {end_srt}\n{phrase_txt}\n\n")
                srt_idx += 1

        # 2. Gameplay event badges (if present and distinct)
        if events:
            for ev in events:
                ev_start = getattr(ev, "start_time", 0.0)
                ev_end = getattr(ev, "end_time", ev_start + 1.2)
                ev_desc = getattr(ev, "description", "")
                if ev_desc:
                    start_ass = format_ass_time(ev_start)
                    end_ass = format_ass_time(ev_end)
                    ass_lines.append(f"Dialogue: 0,{start_ass},{end_ass},ActionBadge,,0,0,0,,{{\\fad(150,150)}}{ev_desc}\n")

        # Write ASS file
        with open(output_path, "w", encoding="utf-8") as f:
            f.writelines(ass_lines)

        # Write SRT file alongside
        srt_path = output_path.with_suffix(".srt")
        try:
            with open(srt_path, "w", encoding="utf-8") as f:
                f.writelines(srt_entries)
        except Exception as e:
            logger.warning(f"Could not write SRT closed captions: {e}")

        logger.info(f"Generated {len(cues)} commentary subtitle lines at: {output_path}")
        return output_path

    def generate_commentary_track(
        self,
        duration: float,
        output_path: Path,
        events: Optional[List[Any]] = None,
        episode_number: Optional[int] = None,
        persona: CommentaryPersona = CommentaryPersona.CASUAL,
        include_bgm: bool = True,
        bgm_audio: Optional[Path] = None,
        volume_boost_db: str = "+1dB",
        bgm_volume_db: str = "-22dB",
        ducking_ratio: float = 3.5,
        min_cue_interval: float = 25.0,
        raw_game_audio: Optional[Path] = None,
        language: str = "hi",
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
    ) -> Path:
        """One-stop workflow: Generates script, synthesizes neural voice, and produces final master audio track."""
        try:
            self.primary_language = language
            output_path.parent.mkdir(parents=True, exist_ok=True)

            # 1. Script generation (+ optional Gemini human prosody polish)
            cues = self.generate_script(
                events=events,
                duration=duration,
                episode_number=episode_number,
                persona=persona,
                min_cue_interval=min_cue_interval,
                language=language,
            )
            cues = self.humanize_cues_with_gemini(cues=cues, language=language, persona=persona)
            logger.info(
                f"Generated {len(cues)} commentary cues ({language.upper()}) for duration {duration:.1f}s ({persona.value})"
            )

            # 2. Synthesis (with WordBoundary capture) & exact non-overlapping duration alignment
            self.synthesize_all_cues(
                cues,
                persona=persona,
                language=language,
                voice=voice,
                rate=rate,
                pitch=pitch,
            )
            self.align_cues_to_audio_durations(cues=cues, total_duration=duration, min_gap=0.5)

            # 3. Synchronized subtitles generation (.ass and .srt)
            self.last_cues = cues
            try:
                sub_path = output_path.with_suffix(".ass")
                self.generate_subtitles(cues=cues, output_path=sub_path, events=events)
                logger.info(f"Generated synchronized commentary subtitles: {sub_path}")
            except Exception as se:
                logger.warning(f"Commentary subtitle generation degraded: {se}")

            # 4. Timeline assembly
            raw_voice_path = self.temp_dir / f"timeline_voice_{output_path.stem}.m4a"
            self.build_timeline_commentary_track(
                cues=cues,
                total_duration=duration,
                output_path=raw_voice_path,
            )

            # 5. Mix or Pure Voice
            if include_bgm and bgm_audio and bgm_audio.exists():
                logger.info(f"Mixing commentary with background music loop ({bgm_volume_db}) via sidechain ducking (ratio {ducking_ratio})...")
                return self.mix_commentary_with_bgm(
                    commentary_audio=raw_voice_path,
                    bgm_audio=bgm_audio,
                    output_audio_path=output_path,
                    raw_game_audio=raw_game_audio,
                    voice_volume_boost_db=volume_boost_db,
                    bgm_volume_db=bgm_volume_db,
                    ducking_ratio=ducking_ratio,
                    duration=duration,
                )
            else:
                logger.info("Normalizing pure voice commentary track (Zero added BGM)...")
                return self.normalize_pure_voice_track(
                    raw_voice_audio=raw_voice_path,
                    output_audio_path=output_path,
                    volume_boost_db=volume_boost_db,
                )

        except CommentaryError:
            raise
        except Exception as e:
            raise CommentaryError(
                operation="generate_commentary_track",
                root_cause=str(e),
                recovery_action="Fallback to standard background music loop.",
                file_path=str(output_path),
            )

    def render_commentary_video(
        self,
        video_input: Path,
        mixed_audio_input: Path,
        output_video_path: Path,
        duration: Optional[float] = None,
    ) -> Path:
        """Muxes the final mixed commentary audio with gameplay video."""
        output_video_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "ffmpeg", "-y",
            "-i", str(video_input),
            "-i", str(mixed_audio_input),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
        ]
        if duration:
            cmd.extend(["-t", str(duration)])
        cmd.append(str(output_video_path))

        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        logger.info(f"Rendered final commentary video: {output_video_path}")
        return output_video_path

    def translate_cues(
        self,
        cues: List[CommentaryCue],
        target_lang: str,
        gemini_api_key: Optional[str] = None,
        gemini_model: str = "gemini-2.5-flash",
    ) -> List[CommentaryCue]:
        """Translates a list of commentary cues into a target regional language.

        Uses Gemini AI when an API key is available for authentic gaming idioms;
        falls back gracefully to offline deterministic gaming dictionary replacement.
        """
        target_clean = (target_lang or "en").lower().strip()
        current_primary = getattr(self, "primary_language", "hi")
        if not cues or target_clean == current_primary:
            return [
                CommentaryCue(
                    start_time=c.start_time,
                    text=c.text,
                    style=c.style,
                    duration=c.duration,
                    topic=c.topic,
                )
                for c in cues
            ]

        # 1. Attempt high-fidelity Gemini translation if configured
        api_key = gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        if api_key and api_key != "your-gemini-api-key-here" and len(api_key) > 10:
            try:
                from google import genai
                client = genai.Client(api_key=api_key)

                lang_names = {
                    "de": "German (Deutsch)",
                    "es": "Spanish (Español)",
                    "ru": "Russian (Русский)",
                    "fr": "French (Français)",
                    "en": "English",
                    "hi": "Hindi / Hinglish",
                }
                target_name = lang_names.get(target_lang, target_lang)

                texts_to_translate = [c.text for c in cues]
                prompt = (
                    f"You are a professional video game localization and dubbing director for 'Last Day on Earth: Survival'.\n"
                    f"Translate the following spoken walkthrough commentary dialogue cues into {target_name}.\n"
                    f"Requirements:\n"
                    f"- Keep the tone natural, conversational, friendly, and soft-spoken.\n"
                    f"- Maintain authentic LDoE gamer terminology (e.g., Bunker Alfa, Chopper, Wall trick, spitters, etc.).\n"
                    f"- Return a strict JSON array of translated strings with the exact same number of items ({len(texts_to_translate)} items):\n"
                    f"[\"translated cue 1\", \"translated cue 2\", ...]\n"
                    f"Original cues:\n"
                    f"{json.dumps(texts_to_translate, ensure_ascii=False)}"
                )

                response = client.models.generate_content(
                    model=gemini_model,
                    contents=prompt,
                )
                raw_text = response.text.strip()
                if raw_text.startswith("```"):
                    raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
                    raw_text = re.sub(r"\s*```$", "", raw_text)

                translated_texts = json.loads(raw_text)
                if isinstance(translated_texts, list) and len(translated_texts) == len(cues):
                    logger.info(f"Successfully translated {len(cues)} commentary cues to {target_name} via Gemini AI")
                    return [
                        CommentaryCue(
                            start_time=c.start_time,
                            text=str(translated_texts[idx]),
                            style=c.style,
                            duration=c.duration,
                            topic=c.topic,
                        )
                        for idx, c in enumerate(cues)
                    ]
            except Exception as e:
                logger.warning(
                    f"Gemini translation to {target_lang} degraded: {e}. Falling back to deterministic dictionary localization."
                )

        # 2. Resilient Fallback: Deterministic vocabulary replacement & contextual phrasing
        from src.publisher.localization import MetadataLocalizer
        localizer = MetadataLocalizer()

        translated_cues: List[CommentaryCue] = []
        for c in cues:
            localized_text = localizer.localize_text(c.text, target_lang)
            translated_cues.append(
                CommentaryCue(
                    start_time=c.start_time,
                    text=localized_text,
                    style=c.style,
                    duration=c.duration,
                    topic=c.topic,
                )
            )

        logger.info(
            f"Generated deterministic localized commentary cues for {target_lang.upper()} ({len(cues)} cues)"
        )
        return translated_cues

    async def synthesize_all_regional_cues_async(
        self,
        cues: List[CommentaryCue],
        lang: str,
    ) -> List[CommentaryCue]:
        """Asynchronously synthesizes all commentary audio cues for a regional voice."""
        reg_info = REGIONAL_VOICE_MAP.get(lang, REGIONAL_VOICE_MAP.get("de", {}))
        voice = reg_info.get("voice", "de-DE-KillianNeural")
        rate = reg_info.get("rate", "-3%")
        pitch = reg_info.get("pitch", "-2Hz")
        volume = reg_info.get("volume", "-2%")

        config = PersonaConfig(
            persona=CommentaryPersona.SOFT,
            voice=voice,
            rate=rate,
            pitch=pitch,
            volume=volume,
            description=f"Regional voice for {lang}",
        )
        for idx, cue in enumerate(cues):
            cue_file = self.temp_dir / f"cue_{lang}_{idx:03d}.mp3"
            dur = await self._synthesize_single_cue(cue, config, cue_file)
            if dur > 0.0:
                logger.info(
                    f"Generated {lang.upper()} commentary cue #{idx+1} ({dur:.2f}s) at offset {cue.start_time:.1f}s"
                )
        return cues

    def synthesize_regional_audio_track(
        self,
        cues: List[CommentaryCue],
        lang: str,
        total_duration: float,
        output_path: Path,
        bgm_audio: Optional[Path] = None,
        include_bgm: bool = True,
        volume_boost_db: str = "+1dB",
        bgm_volume_db: str = "-22dB",
        ducking_ratio: float = 3.5,
        events: Optional[List[Any]] = None,
    ) -> Tuple[Path, Path]:
        """Synthesizes a localized audio track and matching .srt closed-caption track.

        Returns:
            Tuple of (audio_path, srt_path)
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)
        # Synthesize cues with WordBoundary telemetry and de-overlap exact durations
        asyncio.run(self.synthesize_all_regional_cues_async(cues, lang))
        self.align_cues_to_audio_durations(cues=cues, total_duration=total_duration, min_gap=0.5)

        # Build timeline WAV
        raw_voice_path = self.temp_dir / f"timeline_voice_{lang}_{output_path.stem}.m4a"
        self.build_timeline_commentary_track(
            cues=cues,
            total_duration=total_duration,
            output_path=raw_voice_path,
        )

        # Mix or Pure Voice
        if include_bgm and bgm_audio and bgm_audio.exists():
            final_audio = self.mix_commentary_with_bgm(
                commentary_audio=raw_voice_path,
                bgm_audio=bgm_audio,
                output_audio_path=output_path,
                voice_volume_boost_db=volume_boost_db,
                bgm_volume_db=bgm_volume_db,
                ducking_ratio=ducking_ratio,
                duration=total_duration,
            )
        else:
            final_audio = self.normalize_pure_voice_track(
                raw_voice_audio=raw_voice_path,
                output_audio_path=output_path,
                volume_boost_db=volume_boost_db,
            )

        # Generate subtitles in ASS and SRT
        ass_path = output_path.with_suffix(".ass")
        self.generate_subtitles(cues=cues, output_path=ass_path, events=events)
        srt_path = output_path.with_suffix(".srt")

        logger.info(f"Regional track complete for {lang.upper()}: audio={final_audio}, srt={srt_path}")
        return final_audio, srt_path

    def generate_multilingual_package(
        self,
        duration: float,
        base_cues: List[CommentaryCue],
        output_dir: Path,
        target_languages: Optional[List[str]] = None,
        bgm_audio: Optional[Path] = None,
        events: Optional[List[Any]] = None,
        gemini_api_key: Optional[str] = None,
    ) -> Dict[str, Dict[str, Path]]:
        """Generates localized audio tracks and SRT subtitle files across all target languages.

        Returns:
            Mapping of language code -> dict(audio=Path, srt=Path)
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        langs = target_languages or ["de", "es", "ru", "fr"]
        package: Dict[str, Dict[str, Path]] = {}

        for lang in langs:
            try:
                logger.info(f"Generating multilingual audio and caption package for: {lang.upper()}")
                translated = self.translate_cues(
                    cues=base_cues,
                    target_lang=lang,
                    gemini_api_key=gemini_api_key,
                )
                lang_audio_path = output_dir / f"commentary_{lang}.m4a"
                audio_p, srt_p = self.synthesize_regional_audio_track(
                    cues=translated,
                    lang=lang,
                    total_duration=duration,
                    output_path=lang_audio_path,
                    bgm_audio=bgm_audio,
                    events=events,
                )
                package[lang] = {
                    "audio": audio_p,
                    "srt": srt_p,
                }
            except Exception as e:
                logger.warning(
                    f"Failed to generate multilingual package for {lang}: {e}",
                    extra_data={"operation": "generate_multilingual_package", "lang": lang},
                )

        # Write manifest
        manifest_data = {
            "duration": duration,
            "languages": {
                lang: {
                    "audio": str(paths["audio"].name),
                    "srt": str(paths["srt"].name),
                    "voice": REGIONAL_VOICE_MAP.get(lang, {}).get("voice", ""),
                }
                for lang, paths in package.items()
            },
        }
        manifest_path = output_dir / "multilingual_manifest.json"
        try:
            manifest_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
        except Exception as me:
            logger.warning(f"Could not write multilingual manifest: {me}")

        return package
