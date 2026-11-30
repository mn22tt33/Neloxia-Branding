with open(r'C:\Users\HOSSAM\Desktop\QUIZORA\data\python_raw_answers.txt', 'r', encoding='utf-8') as f:
    text = f.read()

pos = text.find('7.6')
if pos != -1:
    print(text[pos-200:pos+300])
