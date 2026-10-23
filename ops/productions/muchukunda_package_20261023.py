"""Owner-supplied production package (2026-10-23): "श्रीकृष्ण, कालयवन और राजा मुचुकुंद — THE SLEEPING KING", 15 scenes /
300 s, imported verbatim as a StoryForge story (one scene per spoken line, in screenplay order; per-character voices)."""
V = {"N": "edge:hi-IN-MadhurNeural@pitch=-4Hz,rate=-6%", "KR": "edge:hi-IN-MadhurNeural@pitch=+6Hz,rate=-8%",
     "KY": "edge:hi-IN-MadhurNeural@pitch=-14Hz,rate=+6%", "M": "edge:hi-IN-MadhurNeural@pitch=-22Hz,rate=-14%",
     "I": "edge:hi-IN-MadhurNeural@pitch=-8Hz,rate=-4%", "NW": "edge:hi-IN-MadhurNeural@pitch=-6Hz,rate=-16%"}
# (speaker, line, visual, cast, shot, camera, beat, emotion, ai_clip)
S = [
 ("N", "हज़ारों वर्षों से... एक योद्धा इस अंधेरी गुफा में सो रहा था।",
  "Pitch-dark ancient mountain cave; a battle-scarred warrior king sleeps on a stone platform under an old brown cloak, only his closed eyes lit by a thin shaft of light; a water drop falls onto the stone floor", ["muchukunda"], "close", "zoom_in", "hook", "mystery", True),
 ("N", "और उसे जगाने की भूल... मृत्यु को निमंत्रण थी!",
  "A dark warrior's silhouette enters the cave and raises his foot over the sleeping king; extreme close-up of the king's trembling eyelids with a faint golden light between them", ["kalayavana", "muchukunda"], "low_angle", "dolly_follow", "hook", "fear", False),
 ("N", "लेकिन इस रहस्य की शुरुआत हुई मथुरा से... जहाँ एक शक्तिशाली योद्धा, कालयवन, श्रीकृष्ण को ललकार रहा था।",
  "Aerial view of ancient fortified Mathura with sandstone walls and crimson banners; a huge army outside the city with war drums; Kalayavana stands at its centre in dark bronze armour", ["kalayavana"], "wide", "crane_up", "story", "tension", False),
 ("KY", "तो तुम हो कृष्ण! आज तुम्हारा अंत निश्चित है!",
  "The city gates open and Krishna walks out alone, unarmed, in yellow pitambara with a peacock feather; Kalayavana faces him with an arrogant smile", ["kalayavana", "krishna"], "medium", "static", "story", "arrogance", False),
 ("KY", "अरे! भाग कहाँ रहे हो?",
  "Krishna smiles mysteriously, turns and runs away; Kalayavana's face shows shock", ["krishna", "kalayavana"], "medium", "pan_left", "twist", "surprise", False),
 ("N", "जिस कृष्ण से बड़े-बड़े योद्धा भय खाते थे... वे आज बिना युद्ध किए आगे बढ़ रहे थे!",
  "Tracking shot beside Krishna running effortlessly across rocky land outside Mathura, Kalayavana chasing furiously behind, the gap between them unchanged", ["krishna", "kalayavana"], "full", "dolly_follow", "story", "mystery", True),
 ("KY", "रुको कृष्ण! क्या यही है तुम्हारा पराक्रम?",
  "Tight close-up of Kalayavana's enraged face as he runs, dust rising under his feet", ["kalayavana"], "close", "handheld", "story", "anger", False),
 ("N", "कालयवन समझ नहीं पाया... कृष्ण उससे बच नहीं रहे थे। वे उसे कहीं ले जा रहे थे!",
  "Krishna glances back completely composed; a distant mountain range rises ahead of the two runners", ["krishna", "kalayavana"], "wide", "zoom_out", "twist", "curiosity", False),
 ("N", "मथुरा पर संकट मंडरा रहा था। एक ओर कालयवन की विशाल सेना... और दूसरी ओर जरासंध के बार-बार होने वाले आक्रमण।",
  "Flashback: thousands of spears of Kalayavana's army fill the horizon outside Mathura; a second distant army appears as a symbolic shadowy vision in the clouds", [], "high_angle", "pan_right", "story", "danger", False),
 ("N", "श्रीकृष्ण ने पहले अपने लोगों की सुरक्षा सुनिश्चित की। अब उन्हें कालयवन का सामना करना था।",
  "Families entering a magnificent fortified coastal city of Dwarka; waves strike its golden walls", [], "wide", "crane_up", "story", "relief", False),
 ("N", "लेकिन उनका उपाय... किसी ने सोचा भी नहीं था!",
  "Krishna running toward the mountains, close on his perfectly confident face", ["krishna"], "close", "dolly_follow", "twist", "confidence", False),
 ("N", "बहुत समय पहले... इक्ष्वाकु वंश में जन्मे राजा मुचुकुंद ने देवताओं की रक्षा के लिए असुरों से भयंकर युद्ध किए थे।",
  "Distant past: a vast celestial battlefield under dark clouds, blazing arrows; King Muchukunda, younger with a darker beard, in gold and maroon royal armour, rides a golden chariot", ["muchukunda"], "wide", "crane_up", "story", "awe", False),
 ("I", "महाराज मुचुकुंद! आपका पराक्रम देवताओं के लिए महान सहारा बना है!",
  "Muchukunda raises his bow and commands the celestial army; behind him Lord Indra watches the battle with admiration", ["muchukunda", "indra"], "low_angle", "tilt_up", "story", "pride", False),
 ("N", "युद्ध पर युद्ध... और वर्षों की अथक रक्षा ने राजा को अत्यंत थका दिया।",
  "Montage of battles as seasons change; Muchukunda's armour becomes damaged and his eyes grow exhausted", ["muchukunda"], "close", "zoom_in", "story", "weariness", False),
 ("I", "राजन्! आपने हमारा महान उपकार किया है। अब अपनी इच्छानुसार वर माँगिए।",
  "Radiant celestial hall with carved pillars; Indra stands before Muchukunda, who lowers his sword", ["indra", "muchukunda"], "medium", "static", "story", "gratitude", False),
 ("M", "देवराज... मैं युद्धों से थक चुका हूँ। मुझे अब केवल विश्राम चाहिए।",
  "Close-up of Muchukunda's weary face looking toward a peaceful horizon", ["muchukunda"], "close", "zoom_in", "story", "weariness", False),
 ("I", "तथास्तु! आपकी निद्रा भंग करने वाला... आपकी क्रोधित दृष्टि से भस्म हो जाएगा!",
  "Celestial golden light surrounds Muchukunda as Indra, seen from a low angle, raises his hand granting the boon", ["indra", "muchukunda"], "low_angle", "tilt_up", "twist", "awe", False),
 ("N", "वरदान पाकर मुचुकुंद एक निर्जन पर्वतीय गुफा में गहरी निद्रा में सो गए।",
  "Muchukunda enters a quiet mountain cave, sets his sword and bow against the rock wall and slowly lies down on a stone platform", ["muchukunda"], "wide", "static", "story", "calm", False),
 ("N", "बाहर संसार बदलता रहा। राजवंश मिटते गए। पीढ़ियाँ बीतती रहीं।",
  "Epic time-lapse outside the cave: suns rise and set, forests grow and fall, rocks weather", [], "wide", "zoom_out", "story", "wonder", False),
 ("NW", "लेकिन उस गुफा में... राजा मुचुकुंद की नींद अब भी अटूट थी!",
  "Inside the cave the sleeping king lies exactly as before, untouched by time", ["muchukunda"], "close", "zoom_in", "story", "suspense", False),
 ("KY", "कृष्ण! कितना भागोगे? सामने आकर युद्ध करो!",
  "Present day: Kalayavana chases Krishna up a steep winding mountain pass in late-afternoon light", ["kalayavana", "krishna"], "full", "dolly_follow", "action", "anger", True),
 ("N", "हर बार कृष्ण इतने निकट दिखाई देते... मानो अगले ही क्षण पकड़े जाएँगे।",
  "Side close-up: Kalayavana lunges, his fingers almost touching Krishna's yellow garment, but Krishna stays just beyond his grasp", ["kalayavana", "krishna"], "close", "handheld", "action", "tension", False),
 ("KY", "अच्छा! अब इस अंधेरी गुफा में छिपोगे?",
  "The chase reaches the mouth of an enormous dark cave; Krishna walks in; Kalayavana stops for a moment at the entrance", ["kalayavana", "krishna"], "wide", "zoom_in", "action", "mockery", False),
 ("KY", "हा हा हा! भागते-भागते थक गए कृष्ण?",
  "Kalayavana's point of view inside the dark cave: a human figure resting in the distance on a stone platform", ["kalayavana", "muchukunda"], "over_shoulder", "dolly_follow", "action", "mockery", False),
 ("N", "अहंकार में डूबे कालयवन ने उस सोए हुए व्यक्ति को श्रीकृष्ण समझ लिया।",
  "Kalayavana approaches the sleeping Muchukunda; his shadow falls across the sleeping king's face", ["kalayavana", "muchukunda"], "medium", "dolly_follow", "action", "arrogance", False),
 ("NW", "उसे पता नहीं था... कि वह किसके सामने खड़ा है!",
  "Close-up of Kalayavana's foot beside the sleeping king, then the king's closed eyes", ["kalayavana", "muchukunda"], "close", "static", "action", "suspense", False),
 ("KY", "उठो कृष्ण! अब सोने का नाटक कब तक करोगे?",
  "Kalayavana bends toward the sleeping king and laughs with contempt", ["kalayavana", "muchukunda"], "medium", "static", "climax", "contempt", False),
 ("NW", "और उसी क्षण... कालयवन ने अपनी मृत्यु को जगा दिया!",
  "Kalayavana kicks the sleeping king; dust rises from the cave floor; extreme close-up of Muchukunda's fingers moving and his eyelids beginning to open", ["kalayavana", "muchukunda"], "extreme_close", "zoom_in", "climax", "dread", True),
 ("M", "कौन... मेरी निद्रा भंग करने का साहस कर रहा है?",
  "Muchukunda slowly opens his eyes; a supernatural golden-white radiance lights his face as he looks toward Kalayavana", ["muchukunda"], "close", "zoom_in", "climax", "anger", True),
 ("KY", "ये... ये कैसी अग्नि है?!",
  "Kalayavana freezes, his arrogance turning to terror, a golden-white flash reflected in his eyes", ["kalayavana"], "extreme_close", "static", "climax", "terror", False),
 ("N", "मुचुकुंद की क्रोधित दृष्टि पड़ते ही... कालयवन एक क्षण में भस्म हो गया!",
  "Divine golden-white radiance engulfs Kalayavana; his figure becomes a glowing silhouette and dissolves into drifting ash; his empty bronze armour falls onto the stone floor; no blood or gore", ["kalayavana"], "wide", "static", "climax", "awe", True),
 ("M", "यह कौन था? और मैं कितने समय से सो रहा हूँ?",
  "The ashes settle; Muchukunda sits upright on the stone platform and looks, confused, at the abandoned armour", ["muchukunda"], "medium", "static", "action", "confusion", False),
 ("N", "तभी उस अंधकार में एक दिव्य प्रकाश प्रकट हुआ। सामने खड़े थे... स्वयं भगवान श्रीकृष्ण!",
  "Soft golden light spreads through the cave and Krishna becomes visible within it, serene, seen from a low angle", ["krishna"], "low_angle", "orbit", "twist", "wonder", True),
 ("M", "आप कौन हैं, प्रभु? आपका तेज इस अंधकार को दूर कर रहा है!",
  "Muchukunda looks up at Krishna with wonder, the divine light on his face", ["muchukunda", "krishna"], "close", "zoom_in", "action", "wonder", False),
 ("KR", "राजन्, इस जन्म में मुझे वासुदेव का पुत्र कृष्ण कहते हैं।",
  "Krishna stands gracefully with a gentle aura; a brief four-armed divine vision shimmers behind him", ["krishna"], "medium", "static", "action", "compassion", False),
 ("KR", "तुमने पूर्वकाल में मेरे दर्शन की अभिलाषा की थी। इसीलिए मैं स्वयं तुम्हारे सामने आया हूँ।",
  "Close-up of Krishna's compassionate eyes; Muchukunda folds his hands", ["krishna", "muchukunda"], "close", "zoom_in", "action", "compassion", False),
 ("N", "तब स्पष्ट हुआ... कालयवन का अंत भी हुआ, और एक भक्त को भगवान के दर्शन भी मिले!",
  "Visual montage linking the story: Krishna running, the sleeping king, Kalayavana entering, the king awakening, then Krishna smiling", ["krishna", "muchukunda"], "medium", "pan_right", "action", "revelation", False),
 ("M", "प्रभु... मैंने राजसुख, सामर्थ्य और विजय के पीछे अपना जीवन बिताया।",
  "Muchukunda kneels before Krishna with tears in his eyes; fading reflections of his palace, throne and battles behind him", ["muchukunda", "krishna"], "close", "zoom_in", "action", "remorse", True),
 ("KR", "राजन्, तुम मुझसे कोई भी वर माँग सकते हो।",
  "Krishna extends his hand in blessing toward the kneeling king", ["krishna", "muchukunda"], "medium", "static", "action", "grace", False),
 ("M", "हे प्रभु! मुझे न राज्य चाहिए, न वैभव। मुझे केवल आपके चरणों में अटूट भक्ति चाहिए!",
  "Muchukunda bows deeply at Krishna's feet", ["muchukunda", "krishna"], "low_angle", "zoom_in", "climax", "devotion", False),
 ("KR", "राजन्, तुम्हारी भक्ति अचल रहे। मेरा स्मरण करते हुए तपस्या करो।",
  "Krishna blesses Muchukunda; golden light surrounds them both", ["krishna", "muchukunda"], "medium", "orbit", "lesson", "blessing", False),
 ("N", "कालयवन शक्ति के अहंकार में भस्म हुआ... और मुचुकुंद ने भक्ति में अपना सच्चा मार्ग पाया।",
  "Muchukunda walks out of the cave toward a sunrise over distant mountains, at peace", ["muchukunda"], "wide", "crane_up", "lesson", "peace", False),
 ("N", "यही है श्रीकृष्ण की अद्भुत लीला... जहाँ हर घटना के पीछे एक दिव्य उद्देश्य छिपा है। जय श्रीकृष्ण!",
  "Final majestic image: Krishna stands at the cave entrance at sunrise, his peacock feather moving gently in the breeze", ["krishna"], "low_angle", "zoom_out", "lesson", "devotion", True),
]
CHARACTERS = [
 {"id": "krishna", "name": "Lord Krishna", "description": "Lord Krishna: youthful divine man about 25, radiant deep sapphire-blue skin, lotus-shaped dark brown eyes, long wavy black hair, golden head ornament with a single peacock feather, bright yellow silk pitambara, Kaustubha jewel, Vaijayanti flower garland, gold earrings and ornaments, barefoot, serene knowing smile, two arms"},
 {"id": "kalayavana", "name": "Kalayavana", "description": "Kalayavana: formidable human warrior king in his early forties, tall and heavily muscular, weathered medium-brown skin, broad angular jaw, fierce dark eyes, thick neatly shaped black beard, long black hair tied back, dark bronze engraved armour with restrained crimson accents, deep maroon garments, heavy leather armguards, no helmet, no horns, unarmed"},
 {"id": "muchukunda", "name": "King Muchukunda", "description": "King Muchukunda: noble aged warrior king of the Ikshvaku dynasty, about 55, broad-shouldered, deep-set commanding brown eyes, prominent nose, weathered medium-brown skin, long grey-black hair, long slightly unkempt grey-black beard, cream-coloured dhoti and weathered brown cloak, traditional metal armlets and simple royal bracelets"},
 {"id": "indra", "name": "Lord Indra", "description": "Lord Indra: majestic king of the devas, about 40, warm golden-brown skin, neatly arranged dark hair, clean-shaven, tall golden celestial crown, white and gold silk garments, rich celestial jewellery, holding the vajra ceremonially"},
]
TITLE_HI = "जब श्रीकृष्ण युद्ध से भागे! | कालयवन और मुचुकुंद की रहस्यमयी कथा"
TITLE_EN = "When Krishna Ran From Battle! | The Mystery of Kalayavana and Muchukunda"
THUMB = "आँख खुली... मृत्यु हुई!"
DESCRIPTION = """जब शक्तिशाली कालयवन ने भगवान श्रीकृष्ण को युद्ध के लिए ललकारा, तब श्रीकृष्ण उससे युद्ध करने के बजाय आगे बढ़ने लगे।

लेकिन भगवान श्रीकृष्ण ऐसा क्यों कर रहे थे?

वे कालयवन को एक ऐसी गुफा की ओर ले जा रहे थे, जहाँ वर्षों से महान राजा मुचुकुंद सो रहे थे।

आखिर कौन थे मुचुकुंद? उन्हें देवताओं से कौन-सा अद्भुत वरदान मिला था? और कालयवन का अंत कैसे हुआ?

देखिए भगवान श्रीकृष्ण की यह अद्भुत लीला, जहाँ एक अहंकारी योद्धा का अंत हुआ और एक महान भक्त को भगवान के दर्शन प्राप्त हुए।

📖 कथा का आधार: श्रीमद्भागवत महापुराण, दशम स्कंध, अध्याय 50–51 तथा विष्णु पुराण।

इस वीडियो के संवाद और कुछ दृश्य नाटकीय प्रस्तुति के लिए रूपांतरित किए गए हैं।

🙏 जय श्रीकृष्ण!

#Krishna #Muchukunda #Kalayavana #KrishnaStories #HinduMythology #ShrimadBhagavatam #HindiAnimation"""
SOURCE = ("Kalayavana, an invincible invading warrior, challenged Krishna at Mathura. Krishna, after securing his people in "
          "Dwarka, walked out unarmed and ran; Kalayavana chased him into a mountain cave. There King Muchukunda of the "
          "Ikshvaku dynasty slept: after fighting for the devas for ages he had received the boon of long sleep, and whoever "
          "woke him would be burned by his glance. Mistaking the sleeper for Krishna, Kalayavana kicked him; Muchukunda woke "
          "and his gaze burned Kalayavana to ash. Krishna then revealed himself; Muchukunda, who had long wished to see the "
          "Lord, asked only for devotion and went to do penance. (Srimad Bhagavatam 10.50-51)")
