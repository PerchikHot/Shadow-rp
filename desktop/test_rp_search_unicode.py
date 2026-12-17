import unittest
from rp_chat import search_all_stories


class GlobalSearchUnicodeTests(unittest.TestCase):
    def test_composed_and_decomposed_cyrillic_are_found_in_either_direction(self):
        composed = 'Подъём начинается'
        decomposed = 'Подъе\u0308м начинается'
        self.cases = {'Альфа': {'messages': [
            {'role': 'user', 'content': ('Straße ' * 45) + decomposed},
            {'role': 'assistant', 'content': composed},
            {'role': 'assistant', 'content': 'Подъем начинается'},
        ]}}
        original = self.cases['Альфа']['messages'][0]['content']
        for q in ('подъём', 'ПОДЪЕ\u0308М'):
            with self.subTest(q=q):
                hits = search_all_stories(self.cases, q)
                self.assertEqual([(n,i,r) for n,i,r,_ in hits],
                                 [('Альфа',0,'user'),('Альфа',1,'assistant')])
                self.assertIn(composed, hits[0][3])
                self.assertLessEqual(len(hits[0][3]), 140)
                self.assertEqual(self.cases['Альфа']['messages'][0]['content'], original)
        self.assertEqual([i for _,i,_,_ in search_all_stories(self.cases,
                           'role:персонаж подъе\u0308м')], [1])
