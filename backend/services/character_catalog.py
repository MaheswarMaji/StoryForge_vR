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
     "Ganesha: ELEPHANT HEAD with a single tusk and curled trunk, pot-bellied human body, pink-orange skin, golden crown, "
     "yellow dhoti, four arms holding a modak sweet, axe, noose and lotus, a small mouse companion"),
    ("kartikeya", "Kartikeya", ["Murugan", "Skanda", "Subramanya", "Kumara"], "deity",
     "Kartikeya: human face, youthful warrior god, golden skin, golden crown, red dhoti, holding a vel spear, riding or "
     "standing beside a peacock"),
    ("vishnu", "Vishnu", ["Narayana", "Hari", "Narayan"], "deity",
     "Vishnu: human face, blue skin, tall golden crown, yellow silk dhoti, four arms holding a conch, a spinning discus "
     "(Sudarshana chakra), a mace and a lotus, Kaustubha jewel, serene smile"),
    ("lakshmi", "Lakshmi", ["Laxmi", "Shri", "Sri"], "deity",
     "Lakshmi: human face, golden skin, red silk sari with gold border, gold crown and jewellery, four arms, gold coins "
     "falling from one palm, standing on a pink lotus"),
    ("brahma", "Brahma", ["Brahmadeva", "Prajapati"], "deity",
     "Brahma: four bearded human faces looking in four directions, golden skin, white beard, crown, white and saffron "
     "robes, four arms holding the Vedas, a water pot, prayer beads and a ladle, seated on a lotus"),
    ("saraswati", "Saraswati", ["Sarasvati", "Sharada", "Vani"], "deity",
     "Saraswati: human face, fair skin, white silk sari, pearl jewellery, four arms playing a veena and holding a book "
     "and prayer beads, a white swan beside her"),
    ("durga", "Durga", ["Durga Maa", "Ambe", "Bhavani"], "deity",
     "Durga: human face, golden skin, fierce calm eyes, red sari, golden crown, ten arms holding weapons (trident, "
     "sword, discus, bow), riding a lion"),
    ("kali", "Kali", ["Mahakali", "Kalika"], "deity",
     "Kali: human face, dark blue-black skin, wild black hair, red tongue out, three eyes, garland of skulls, skirt of "
     "arms, four arms holding a sword and a severed head"),
    ("hanuman", "Hanuman", ["Bajrangbali", "Maruti", "Anjaneya", "Pavanputra"], "deity",
     "Hanuman: MONKEY FACE with a red-orange muzzle, muscular body, orange-red fur, golden crown and armlets, red dhoti, "
     "long tail, holding a golden mace"),
    ("rama", "Rama", ["Ram", "Shri Ram", "Raghava", "Ramachandra"], "deity",
     "Rama: human face, blue-green skin, calm noble face, golden crown, yellow dhoti, bow (Kodanda) and quiver of arrows"),
    ("sita", "Sita", ["Janaki", "Vaidehi", "Maithili"], "deity",
     "Sita: human face, fair skin, gentle eyes, red bindi, saffron and red silk sari, gold jewellery, long black braid"),
    ("lakshmana", "Lakshmana", ["Laxman", "Lakshman"], "epic",
     "Lakshmana: human face, fair golden skin, young warrior prince, golden crown, saffron dhoti, bow and arrows"),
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
     "Arjuna: human face, fair skin, young warrior prince, golden crown, blue armour over a white dhoti, holding the "
     "Gandiva bow"),
    ("bhishma", "Bhishma", ["Devavrata", "Pitamaha"], "epic",
     "Bhishma: human face, elderly warrior with a long white beard and white hair, silver armour, white robes, bow"),
    ("yashoda", "Yashoda", ["Yashoda Maiya"], "epic",
     "Yashoda: human face, warm motherly village woman, yellow and green sari, gold jewellery, kind smile"),
    # ---- archetypes ----
    ("young_child", "Young Child", ["child", "kid", "little one", "baccha", "bachcha"], "archetype",
     "a cheerful Indian child about 6 years old, round face, big curious eyes, short black hair, simple cotton kurta"),
    ("young_girl", "Young Girl", ["girl", "little girl", "village girl", "ladki", "beti", "daughter"], "archetype",
     "an Indian girl about 10 years old, two braided black plaits with ribbons, bright eyes, cotton frock with a dupatta"),
    ("young_boy", "Young Boy", ["boy", "little boy", "village boy", "ladka", "beta", "son"], "archetype",
     "an Indian boy about 10 years old, short black hair, cheerful face, white kurta and shorts, barefoot"),
    ("teen_girl", "Teenage Girl", ["teenager girl", "young woman", "maiden", "kanya"], "archetype",
     "an Indian teenage girl, long black hair in a braid, bright eyes, salwar kameez with a dupatta"),
    ("teen_boy", "Teenage Boy", ["teenager", "young man", "youth", "yuvak"], "archetype",
     "an Indian teenage boy, short wavy hair, slim build, simple kurta-pyjama"),
    ("mother", "Mother", ["mom", "maa", "mata", "amma", "village mother"], "archetype",
     "an Indian mother in her thirties, kind face, red bindi, black hair in a bun, simple cotton sari"),
    ("father", "Father", ["dad", "papa", "pita", "baba", "village father"], "archetype",
     "an Indian father in his late thirties, short black hair, neat moustache, kurta and dhoti"),
    ("grandfather", "Grandfather", ["old man", "aged man", "elderly man", "dada", "nana", "grandpa", "old person"], "archetype",
     "an elderly Indian man, white hair and white beard, wrinkled kind face, round spectacles, white kurta and dhoti, walking stick"),
    ("grandmother", "Grandmother", ["old woman", "aged woman", "elderly woman", "dadi", "nani", "grandma", "thakurma"], "archetype",
     "an elderly Indian woman, silver hair in a bun, wrinkled smiling face, white sari with a thin border"),
    ("villager_man", "Village Man", ["villager", "farmer", "kisan", "peasant", "village person"], "archetype",
     "an Indian village farmer, sun-tanned skin, moustache, white turban, white dhoti and vest, a cloth over the shoulder"),
    ("villager_woman", "Village Woman", ["village woman", "farmer's wife", "gaon ki aurat"], "archetype",
     "an Indian village woman, sun-tanned skin, nose ring, colourful cotton sari with the end over her head"),
    ("king", "King", ["raja", "maharaja", "emperor", "samrat"], "archetype",
     "an ancient Indian king, dark moustache, jewelled golden crown, red and gold silk robes, pearl necklaces, sword at the waist"),
    ("queen", "Queen", ["rani", "maharani", "empress"], "archetype",
     "an ancient Indian queen, golden crown, red silk sari with gold work, heavy gold jewellery, graceful posture"),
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
     "a modern Indian school teacher, spectacles, neat sari, holding books"),
    ("modern_man", "Modern Man", ["office worker", "man", "citizen"], "archetype",
     "a modern Indian man in his thirties, short hair, light shirt and trousers"),
    ("modern_woman", "Modern Woman", ["woman", "working woman"], "archetype",
     "a modern Indian woman in her thirties, shoulder-length hair, kurta with jeans"),
]

PORTRAIT = ("Character reference sheet portrait of {name}: {description}. Exactly one figure, standing, full body, "
            "facing the viewer, whole head and feet visible, plain light neutral background, no other people, no text")
