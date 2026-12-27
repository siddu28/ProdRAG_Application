import unittest
from tokenizers import Tokenizer
from langchain_text_splitters import RecursiveCharacterTextSplitter

from evals.chunking.corpus import ROOT, split
from evals.chunking.score import pack, bounded


class TokenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tok=Tokenizer.from_file(str(ROOT/"storage/models/bge/tokenizer.json"))
        cls.tok.no_padding()
        cls.tok.no_truncation()

    def test_alignment(self):
        text="alpha   beta gamma delta\n\npumps: one two three four five\nsix seven eight nine"
        splitter=RecursiveCharacterTextSplitter(chunk_size=5,chunk_overlap=2,
            length_function=lambda x:len(self.tok.encode(x,add_special_tokens=False).ids))
        ranges=split(text,splitter)
        self.assertEqual([text[a:b] for a,b in ranges],splitter.split_text(text))
        self.assertTrue(any(y[0]<x[1] for x,y in zip(ranges,ranges[1:])))

    def test_budget_includes_filename_and_partial_text(self):
        corpus={0:dict(start=5,end=12,text="one two",source="doc"),
                1:dict(start=100,end=110,text="three four",source="doc")}
        prefix="CONTENT: doc\none two\n\nCONTENT: doc\nthree"
        cap=len(self.tok.encode(prefix,add_special_tokens=False).ids)
        cost,ends=pack(self.tok,corpus,[0,1],cap)
        self.assertEqual(cost,cap)
        self.assertEqual(ends,{0:12,1:105})
        expected=bounded([{100,101,109}],{1:{0:{100,101,109}}},ends)
        self.assertEqual(expected,dict(coverage=2/3,complete=0.))
        self.assertEqual(pack(self.tok,corpus,[0,1],1),(0,{}))

    def test_overlapping_chunks_count_once(self):
        spans=[{1,2,3,4},{1,2}]
        hits={0:{0:{1,2}},1:{0:{2,3,4}},2:{1:{1,2}}}
        self.assertEqual(bounded(spans,hits,{0:3,1:5,2:3}),dict(coverage=1.,complete=1.))
        self.assertEqual(bounded(spans,hits,{0:3,1:5}),dict(coverage=.5,complete=0.))
