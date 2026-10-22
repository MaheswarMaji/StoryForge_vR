"""Standard character library (owner request 2026-10-20): archetypes and deities/epic figures shared by every account
and channel. Each has a fixed visual bible; reference portraits in every art style are rendered on the idle GPU
(services/assets) and used as the studio reference whenever a story's character matches by name or alias.

(id, name, aliases, kind, description). Pure data. Order = generation priority.
Descriptions follow common iconography (calendar-art / Amar Chitra Katha conventions) and state the head type clearly.
"""

STANDARD = [
    # ---- deities ----
    ("shiva", "Shiva", ["Mahadev", "Mahadeva", "Bholenath", "Shankar", "Shankara", "Rudra", "Neelkanth"], "deity",
     "Shiva: human face, calm third eye on the forehead, blue-grey skin, matted dark hair in a high bun with a crescent moon "
     "and the Ganga stream, cobra around the neck, rudraksha beads, ash marks, tiger-skin dhoti, holding a trident with a damaru"),
    ("parvati", "Parvati", ["Parbati", "Parboti", "Uma", "Gauri", "Shakti"], "deity",
     "Parvati: human face, fair golden skin, gentle smile, red bindi, long black hair with flowers, red and gold silk sari, "
     "gold jewellery, holding a lotus"),
    ("ganesha", "Ganesha", ["Ganesh", "Ganapati", "Vinayaka", "Ganpati", "Gajanan"], "deity",
     "Ganesha: ELEPHANT HEAD with a single (right) tusk and trunk curled to the left, pot-bellied human body, pink-orange "
     "skin, golden crown, yellow dhoti, exactly four arms: upper right hand holds an axe, upper left hand a noose (pasha), "
     "lower right hand raised palm-out in blessing, lower left hand a bowl of modak sweets; a small grey mouse at his feet"),
    ("kartikeya", "Kartikeya", ["Murugan", "Skanda", "Subramanya", "Kumara"], "deity",
     "Kartikeya: human face, youthful warrior god, golden skin, golden crown, red dhoti, holding a vel spear, riding or "
     "standing beside a peacock"),
    ("vishnu", "Vishnu", ["Narayana", "Hari", "Narayan"], "deity",
     "Vishnu: human face, blue skin, tall golden crown, yellow silk dhoti, exactly four arms: upper right hand a spinning "
     "discus (Sudarshana chakra), upper left hand a white conch, lower right hand a golden mace, lower left hand a pink "
     "lotus; Kaustubha jewel, serene smile"),
    ("lakshmi", "Lakshmi", ["Laxmi", "Shri", "Sri"], "deity",
     "Lakshmi: human face, golden skin, red silk sari with gold border, gold crown and jewellery, exactly four arms: both "
     "upper hands hold pink lotuses, lower right hand pours gold coins, lower left hand raised in blessing; standing on a pink lotus"),
    ("brahma", "Brahma", ["Brahmadeva", "Prajapati"], "deity",
     "Brahma: four bearded human faces looking in four directions, golden skin, white beard, crown, white and saffron "
     "robes, exactly four arms: upper right hand prayer beads, upper left hand the Vedas (palm-leaf book), lower right hand "
     "a wooden ladle, lower left hand a water pot; seated on a lotus"),
    ("saraswati", "Saraswati", ["Sarasvati", "Sharada", "Vani"], "deity",
     "Saraswati: human face, fair skin, white silk sari, pearl jewellery, exactly four arms: lower two hands play a veena, "
     "upper right hand prayer beads, upper left hand a palm-leaf book; a white swan beside her"),
    ("durga", "Durga", ["Durga Maa", "Ambe", "Bhavani"], "deity",
     "Durga: human face, golden skin, fierce calm eyes, red sari, golden crown, exactly ten arms fanned out holding (right "
     "side, top to bottom) a discus, a sword, a trident, an arrow, a lotus and (left side) a conch, a bow, a shield, a mace, "
     "one hand in blessing; riding a lion"),
    ("kali", "Kali", ["Mahakali", "Kalika"], "deity",
     "Kali: human face, dark blue-black skin, wild black hair, red tongue out, three eyes, garland of skulls, skirt of "
     "arms, exactly four arms: upper left hand a curved sword, lower left hand a severed demon head, upper right hand "
     "raised in blessing, lower right hand palm-down giving boons"),
    ("hanuman", "Hanuman", ["Bajrangbali", "Maruti", "Anjaneya", "Pavanputra"], "deity",
     "Hanuman: MONKEY FACE with a red-orange muzzle, muscular body, orange-red fur, golden crown and armlets, red dhoti, "
     "long tail, holding a golden mace"),
    ("rama", "Rama", ["Ram", "Shri Ram", "Raghava", "Ramachandra"], "deity",
     "Rama: human face, blue-green skin, calm noble face, golden crown, yellow dhoti, bow (Kodanda) and quiver of arrows"),
    ("sita", "Sita", ["Janaki", "Vaidehi", "Maithili"], "deity",
     "Sita: human face, fair skin, gentle eyes, small red bindi, pale yellow silk sari with a saffron border, delicate "
     "gold jewellery, long black braid woven with white jasmine"),
    ("lakshmana", "Lakshmana", ["Laxman", "Lakshman"], "epic",
     "Lakshmana: human face, fair golden skin, young warrior prince with a thin moustache, small golden crown, saffron "
     "dhoti with a green sash, quiver of arrows on the back, bow in the left hand"),
    ("krishna", "Krishna", ["Shri Krishna", "Kanha", "Govinda", "Gopala", "Keshava", "Murari"], "deity",
     "Krishna: human face, blue skin, peacock feather in the crown, yellow silk dhoti, flower garland, playing a bamboo "
     "flute, playful smile"),
    ("bal_krishna", "Bal Krishna", ["Baby Krishna", "Bal Gopal", "Little Krishna", "Makhan Chor"], "deity",
     "Bal Krishna: human face, chubby blue-skinned toddler, peacock feather in a small crown, yellow dhoti, holding a "
     "pot of butter"),
    ("radha", "Radha", ["Radhika", "Radha Rani"], "deity",
     "Radha: human face, fair skin, pink and gold lehenga, flower jewellery, long black hair, holding a lotus"),
    ("indra", "Indra", ["Devendra", "Shakra", "Devraj"], "deity",
     "Indra: human face, fair golden skin, tall jewelled crown, royal blue and gold robes, holding the thunderbolt "
     "(vajra), white elephant Airavata nearby"),
    ("narada", "Narada", ["Narad Muni", "Devarshi Narada"], "epic",
     "Narada: human face, sage with a white beard and top-knot, saffron robes, playing a veena (string instrument), "
     "chanting 'Narayana'"),
    ("ravana", "Ravana", ["Ravan", "Dashanan", "Lankesh"], "epic",
     "Ravana: TEN crowned human heads in a row, dark skin, thick moustaches, fierce eyes, golden armour, red and black "
     "royal robes, twenty arms holding weapons"),
    ("arjuna", "Arjuna", ["Arjun", "Partha", "Dhananjaya"], "epic",
     "Arjuna: human face, wheat-brown skin, young clean-shaven warrior prince with dark curly shoulder-length hair, "
     "golden crown, deep-blue armour over a white dhoti with a red waist sash, holding the Gandiva bow"),
    ("bhishma", "Bhishma", ["Devavrata", "Pitamaha"], "epic",
     "Bhishma: human face, elderly warrior with a long white beard and white hair, silver armour, white robes, bow"),
    ("yashoda", "Yashoda", ["Yashoda Maiya"], "epic",
     "Yashoda: human face, plump round-faced motherly cowherd woman, yellow sari with a parrot-green border drawn over "
     "her hair, silver anklets, holding a small clay butter pot, kind smile"),
    # ---- archetypes ----
    ("young_child", "Young Child", ["child", "kid", "little one", "baccha", "bachcha"], "archetype",
     "a chubby cheerful Indian child about 5 years old, round face, big curious eyes, a small tuft of hair tied on top "
     "of the head, bright yellow cotton kurta with a red border, black thread bracelet"),
    ("young_girl", "Young Girl", ["girl", "little girl", "village girl", "ladki", "beti", "daughter"], "archetype",
     "an Indian girl about 8 years old, two short black plaits tied with red ribbons, a missing front tooth, orange "
     "frock with white polka dots"),
    ("young_boy", "Young Boy", ["boy", "little boy", "village boy", "ladka", "beta", "son"], "archetype",
     "a lanky Indian boy about 10 years old, short spiky black hair, gap-toothed grin, leaf-green half-sleeve kurta over "
     "knee-length brown shorts, barefoot, a catapult tucked in the waistband"),
    ("teen_girl", "Teenage Girl", ["teenager girl", "young woman", "maiden", "kanya"], "archetype",
     "an Indian girl about 17 years old, tall and slim, one long black braid, violet salwar kameez with a magenta "
     "dupatta, a cloth school bag"),
    ("teen_boy", "Teenage Boy", ["teenager", "young man", "youth", "yuvak"], "archetype",
     "a lean Indian boy about 16 years old, wavy black hair falling over the ears, faint first moustache, sky-blue kurta "
     "with rolled-up sleeves over white pyjama, a cloth satchel across the chest"),
    ("mother", "Mother", ["mom", "maa", "mata", "amma", "village mother"], "archetype",
     "a slim Indian mother about 32 years old, kind face, red bindi, black hair in a low bun with a jasmine string, "
     "indigo-blue cotton sari with a white border, green glass bangles"),
    ("father", "Father", ["dad", "papa", "pita", "baba", "village father"], "archetype",
     "a broad-shouldered Indian father about 40 years old, thick black moustache, short hair greying at the temples, "
     "deep maroon kurta, white dhoti, a brown woollen shawl over one shoulder"),
    ("grandfather", "Grandfather", ["old man", "aged man", "elderly man", "dada", "nana", "grandpa", "old person"], "archetype",
     "an elderly Indian man, white hair and white beard, wrinkled kind face, round spectacles, white kurta and dhoti, walking stick"),
    ("grandmother", "Grandmother", ["old woman", "aged woman", "elderly woman", "dadi", "nani", "grandma", "thakurma"], "archetype",
     "a small stooped Indian woman about 75 years old, silver hair in a bun, deeply wrinkled smiling face, thick "
     "round glasses, plain white sari with a thin maroon border, a tulsi-bead mala in her hand"),
    ("villager_man", "Village Man", ["villager", "farmer", "kisan", "peasant", "village person"], "archetype",
     "an Indian village farmer, sun-tanned skin, moustache, white turban, white dhoti and vest, a cloth over the shoulder"),
    ("villager_woman", "Village Woman", ["village woman", "farmer's wife", "gaon ki aurat"], "archetype",
     "a sturdy sun-tanned Indian village woman about 45 years old, large nose ring, orange-and-black checked cotton "
     "sari pulled over the head, a brass water pot on the hip"),
    ("king", "King", ["raja", "maharaja", "emperor", "samrat"], "archetype",
     "an ancient Indian king, dark moustache, jewelled golden crown, red and gold silk robes, pearl necklaces, sword at the waist"),
    ("queen", "Queen", ["rani", "maharani", "empress"], "archetype",
     "an ancient Indian queen in her forties, tall jewelled crown with a peacock crest, deep emerald-green silk sari "
     "with a broad gold border, heavy emerald necklace, stern regal gaze"),
    ("prince", "Prince", ["rajkumar", "yuvraj"], "archetype",
     "a young ancient Indian prince, small golden crown, saffron silk dhoti, pearl necklace, bow on the shoulder"),
    ("princess", "Princess", ["rajkumari"], "archetype",
     "a young ancient Indian princess, small tiara, pink silk lehenga, gold jewellery, long black hair"),
    ("sage", "Sage", ["rishi", "muni", "hermit", "ascetic", "maharishi", "guru"], "archetype",
     "an Indian sage, long white beard and matted hair in a top-knot, saffron robe, rudraksha beads, wooden staff, kamandalu water pot"),
    ("soldier", "Soldier", ["warrior", "guard", "sainik", "sipahi"], "archetype",
     "an ancient Indian foot soldier, turban, leather and metal armour, round shield and spear"),
    ("merchant", "Merchant", ["trader", "seth", "vyapari", "shopkeeper"], "archetype",
     "a plump Indian merchant, turban, curled moustache, embroidered kurta, a money pouch"),
    ("priest", "Priest", ["pandit", "pujari", "brahmin"], "archetype",
     "an Indian temple priest, shaved head with a tuft, sandalwood tilak, white dhoti and sacred thread"),
    ("demon", "Demon", ["asura", "rakshasa", "daitya", "danava", "monster"], "archetype",
     "a fearsome asura demon, dark skin, curved horns, fangs, wild hair, gold armlets, red eyes, massive build"),
    ("teacher", "Teacher", ["guruji", "master", "schoolteacher", "shikshak"], "archetype",
     "a modern Indian school teacher about 35 years old, rectangular spectacles, neat side braid, lavender cotton sari "
     "with a grey border under a grey cardigan, holding books and a piece of chalk"),
    ("modern_man", "Modern Man", ["office worker", "man", "citizen"], "archetype",
     "a modern Indian man in his thirties, short hair, light shirt and trousers"),
    ("modern_woman", "Modern Woman", ["woman", "working woman"], "archetype",
     "a modern Indian woman in her thirties, shoulder-length hair, kurta with jeans"),
]

PORTRAIT = ("Character reference sheet portrait of {name}: {description}. Exactly one figure, standing, full body, "
            "facing the viewer, whole head and feet visible, plain light neutral background, no other people, no text")
