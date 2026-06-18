#!/usr/bin/env python3
"""Curated inspirational quotes for Binary Veritas images.

A vetted mix of Bible verses (with reference) and famous secular quotes (with
attribution). Kept short so Ideogram 4 renders the text crisply. Edit freely.
"""
import random

# Each entry: (quote_text, attribution). Keep quotes short for clean rendering.
QUOTES = [
    # --- Scripture ---
    ("Be strong and courageous.", "Joshua 1:9"),
    ("The Lord is my light and my salvation.", "Psalm 27:1"),
    ("I can do all things through Christ who strengthens me.", "Philippians 4:13"),
    ("Trust in the Lord with all your heart.", "Proverbs 3:5"),
    ("They who wait for the Lord shall renew their strength.", "Isaiah 40:31"),
    ("The truth will set you free.", "John 8:32"),
    ("Let your light shine before others.", "Matthew 5:16"),
    ("Be still, and know that I am God.", "Psalm 46:10"),
    ("Love is patient, love is kind.", "1 Corinthians 13:4"),
    ("This is the day the Lord has made.", "Psalm 118:24"),
    ("Your word is a lamp to my feet.", "Psalm 119:105"),
    ("Cast all your anxiety on Him.", "1 Peter 5:7"),
    ("With God all things are possible.", "Matthew 19:26"),
    ("Faith is the assurance of things hoped for.", "Hebrews 11:1"),
    ("Walk by faith, not by sight.", "2 Corinthians 5:7"),
    ("Do everything in love.", "1 Corinthians 16:14"),
    ("The joy of the Lord is your strength.", "Nehemiah 8:10"),
    ("He gives power to the faint.", "Isaiah 40:29"),
    ("Weeping may last a night, but joy comes in the morning.", "Psalm 30:5"),
    ("Seek first the kingdom of God.", "Matthew 6:33"),
    # --- Famous quotes ---
    ("The only way to do great work is to love what you do.", "Steve Jobs"),
    ("In the middle of difficulty lies opportunity.", "Albert Einstein"),
    ("What we think, we become.", "Buddha"),
    ("The future belongs to those who believe in their dreams.", "Eleanor Roosevelt"),
    ("It always seems impossible until it is done.", "Nelson Mandela"),
    ("Be the change you wish to see in the world.", "Mahatma Gandhi"),
    ("The unexamined life is not worth living.", "Socrates"),
    ("Out of difficulties grow miracles.", "Jean de La Bruyère"),
    ("Truth is the highest thing that man may keep.", "Geoffrey Chaucer"),
    ("Whatever you are, be a good one.", "Abraham Lincoln"),
    ("Turn your wounds into wisdom.", "Oprah Winfrey"),
    ("The best way out is always through.", "Robert Frost"),
    ("Do what you can, with what you have, where you are.", "Theodore Roosevelt"),
    ("Stars can't shine without darkness.", "Anonymous"),
    ("Courage is grace under pressure.", "Ernest Hemingway"),
    ("Knowing yourself is the beginning of all wisdom.", "Aristotle"),
    ("Fall seven times, stand up eight.", "Japanese Proverb"),
    ("The journey of a thousand miles begins with one step.", "Lao Tzu"),
    ("Hope is the thing with feathers.", "Emily Dickinson"),
    ("Not all those who wander are lost.", "J.R.R. Tolkien"),
    ("Simplicity is the ultimate sophistication.", "Leonardo da Vinci"),
    ("Act as if what you do makes a difference. It does.", "William James"),
    ("Light tomorrow with today.", "Elizabeth Barrett Browning"),
    ("The mind is everything. What you think you become.", "Buddha"),
    ("Well done is better than well said.", "Benjamin Franklin"),
    ("Energy and persistence conquer all things.", "Benjamin Franklin"),
    ("Dream big and dare to fail.", "Norman Vaughan"),
    ("Truth never damages a cause that is just.", "Mahatma Gandhi"),
    ("Keep your face always toward the sunshine.", "Walt Whitman"),
    ("The wound is the place where the light enters you.", "Rumi"),
]


def pick(seed: int):
    """Return (text, attribution) deterministically for a given seed."""
    return QUOTES[seed % len(QUOTES)]


def pick_random():
    return random.choice(QUOTES)


if __name__ == "__main__":
    t, a = pick_random()
    print(f"{t} — {a}")
    print(f"({len(QUOTES)} quotes available)")
