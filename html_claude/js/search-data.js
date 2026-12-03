/*
 * search-data.js — everything the Search page can find.
 *
 * Copied from src/content/pages/search.json in the original site.
 * To add a text, copy one of the entries in SEARCH_RESULTS and change its values.
 * "category" must be one of the filter values below (quran, hadith, tafsir,
 * fiqh, seerah or kalam).
 */

// The filter buttons shown under the search box, in order.
const SEARCH_FILTERS = [
  {
    id: "f-all",
    label: "All",
    value: "all"
  },
  {
    id: "f-quran",
    label: "Quran",
    value: "quran"
  },
  {
    id: "f-hadith",
    label: "Hadith",
    value: "hadith"
  },
  {
    id: "f-tafsir",
    label: "Tafsir",
    value: "tafsir"
  },
  {
    id: "f-fiqh",
    label: "Fiqh",
    value: "fiqh"
  },
  {
    id: "f-seerah",
    label: "Seerah",
    value: "seerah"
  },
  {
    id: "f-kalam",
    label: "Kalam",
    value: "kalam"
  }
];

// Every text that can be found.
const SEARCH_RESULTS = [
  {
    id: "r-001",
    title: "Surah Al-Fatiha — The Opening",
    source: "Quran · Surah 1",
    category: "quran",
    author: "Revelation",
    era: "610 CE",
    excerpt: "In the name of Allah, the Entirely Merciful, the Especially Merciful. All praise is due to Allah, Lord of the worlds — the Entirely Merciful, the Especially Merciful, Sovereign of the Day of Recompense.",
    url: "/texts/quran/al-fatiha"
  },
  {
    id: "r-002",
    title: "Hadith on Intentions — Sahih al-Bukhari",
    source: "Hadith · Bukhari 1",
    category: "hadith",
    author: "Imam al-Bukhari",
    era: "846 CE",
    excerpt: "The Messenger of Allah ﷺ said: 'Actions are judged by intentions, and every person will get the reward according to what he has intended.'",
    url: "/texts/hadith/bukhari-1"
  },
  {
    id: "r-003",
    title: "Tafsir of Ayat al-Kursi — Ibn Kathir",
    source: "Tafsir · Surah 2:255",
    category: "tafsir",
    author: "Ibn Kathir",
    era: "1373 CE",
    excerpt: "This is the greatest verse in the Quran. It speaks of Allah's eternal dominion — He is the Ever-Living, the Sustainer of existence. Neither drowsiness nor sleep overtakes Him.",
    url: "/texts/tafsir/ibn-kathir-2-255"
  },
  {
    id: "r-004",
    title: "On the Pillars of Islam — Al-Muwatta",
    source: "Fiqh · Al-Muwatta",
    category: "fiqh",
    author: "Imam Malik",
    era: "795 CE",
    excerpt: "Islam is built upon five pillars: the testimony of faith, the establishment of prayer, the giving of zakat, the fast of Ramadan, and the pilgrimage to the House of Allah.",
    url: "/texts/fiqh/muwatta-pillars"
  },
  {
    id: "r-005",
    title: "The Birth of the Prophet ﷺ — Sirat Ibn Hisham",
    source: "Seerah · Ibn Hisham",
    category: "seerah",
    author: "Ibn Hisham",
    era: "833 CE",
    excerpt: "The Prophet Muhammad ﷺ was born in Mecca in the Year of the Elephant, on the twelfth of Rabi al-Awwal. His father Abdullah had passed away before his birth, and he was raised by his mother Aminah.",
    url: "/texts/seerah/ibn-hisham-birth"
  },
  {
    id: "r-006",
    title: "The Incoherence of the Philosophers — Al-Ghazali",
    source: "Kalam · Tahafut al-Falasifa",
    category: "kalam",
    author: "Imam al-Ghazali",
    era: "1095 CE",
    excerpt: "The philosophers have erred in twenty matters. Three of these errors constitute unbelief, and seventeen constitute innovation. We shall demonstrate this through rational argument and scriptural evidence.",
    url: "/texts/kalam/tahafut-intro"
  },
  {
    id: "r-007",
    title: "Surah Al-Baqarah — The Cow (Opening Verses)",
    source: "Quran · Surah 2",
    category: "quran",
    author: "Revelation",
    era: "622 CE",
    excerpt: "Alif, Lam, Meem. This is the Book about which there is no doubt, a guidance for those conscious of Allah — who believe in the unseen, establish prayer, and spend out of what We have provided for them.",
    url: "/texts/quran/al-baqarah"
  },
  {
    id: "r-008",
    title: "Hadith on Mercy — Sahih Muslim",
    source: "Hadith · Muslim 2319",
    category: "hadith",
    author: "Imam Muslim",
    era: "875 CE",
    excerpt: "The Prophet ﷺ said: 'Allah has one hundred parts of mercy, of which He sent down one between the jinn, humans, animals, and insects. It is because of this one part that they love one another.'",
    url: "/texts/hadith/muslim-2319"
  },
  {
    id: "r-009",
    title: "Revival of the Religious Sciences — Introduction",
    source: "Kalam · Ihya Ulum al-Din",
    category: "kalam",
    author: "Imam al-Ghazali",
    era: "1095 CE",
    excerpt: "Know that the heart is like a mirror and knowledge is like light. Just as a mirror cannot reflect without polish, the heart cannot receive divine knowledge without purification from worldly attachments.",
    url: "/texts/kalam/ihya-intro"
  },
  {
    id: "r-010",
    title: "On the Obligation of Prayer — Mukhtasar al-Quduri",
    source: "Fiqh · Quduri",
    category: "fiqh",
    author: "Al-Quduri",
    era: "1037 CE",
    excerpt: "Prayer is obligatory upon every Muslim who is sane and has reached the age of puberty. The five daily prayers are: Fajr, Zuhr, Asr, Maghrib, and Isha. Each has its prescribed time and conditions.",
    url: "/texts/fiqh/quduri-prayer"
  },
  {
    id: "r-011",
    title: "The Migration to Medina — Sealed Nectar",
    source: "Seerah · Al-Raheeq al-Makhtum",
    category: "seerah",
    author: "Safi-ur-Rahman al-Mubarakpuri",
    era: "1979 CE",
    excerpt: "The Hijra marked a turning point in Islamic history. The Prophet ﷺ and Abu Bakr left Mecca under cover of night, taking refuge in the Cave of Thawr for three days before journeying north to Medina.",
    url: "/texts/seerah/sealed-nectar-hijra"
  },
  {
    id: "r-012",
    title: "Tafsir of Surah Al-Ikhlas — Al-Jalalayn",
    source: "Tafsir · Al-Jalalayn",
    category: "tafsir",
    author: "Al-Suyuti & Al-Mahalli",
    era: "1505 CE",
    excerpt: "Say: He is Allah, the One. Allah, the Eternal Refuge. He neither begets nor is born. Nor is there to Him any equivalent. This surah is equivalent to one-third of the Quran in reward.",
    url: "/texts/tafsir/jalalayn-ikhlas"
  }
];
