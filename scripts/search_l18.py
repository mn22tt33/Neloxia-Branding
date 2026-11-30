with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\data\python_raw_answers.txt', 'r', encoding='utf-8') as f:
    text = f.read()

# Let's inspect Level 18 Lesson 2 or 3
p18 = text.find('المستوي 18 بايثون')
p19 = text.find('المستوي 19 بايثون')
print(text[p18:p18+2000])
