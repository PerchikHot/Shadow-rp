import unittest
from rp_chat import search_all_stories


class GlobalSpeakerTests(unittest.TestCase):
    def test_existing_role_filter_applies_across_stories_without_reindexing(self):
        cards = {
            'Альфа': {'messages': [
                {'role':'user','content':'Портал здесь'},
                {'role':'assistant','content':'Портал закрыт'}]},
            'Бета': {'messages': [
                {'role':'assistant','content':'Ищу портал'},
                {'role':'user','content':'Открываю портал'}]},
        }
        def positions(query):
            return [(name, idx) for name, idx, *_ in search_all_stories(cards, query)]
        self.assertEqual(positions('role:игрок портал'), [('Альфа',0),('Бета',1)])
        self.assertEqual(positions('role:character портал'), [('Альфа',1),('Бета',0)])
        self.assertEqual(positions('role:incorrect портал'), [])
        self.assertEqual(positions('role:player'), [])
